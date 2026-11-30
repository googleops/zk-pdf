//! Claim evaluation over `Text(S, p)` (spec §5): C-substring, C-field and C-commit.
//!
//! No public offset: claims are matched against the whole page text. C-field reads the token
//! after the anchor and compares the value privately (the value never becomes public).

use crate::bail;
use crate::error::{Code, Result};
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;

/// The claim `φ` (its public part). Private parameters travel in [`ClaimWitness`].
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum Claim {
    /// `T` occurs in the page text; `T` itself is public.
    Substring { text: Vec<u8> },
    /// `T` occurs; only `SHA-256(T)` is public.
    SubstringHidden { h_text: [u8; 32] },
    /// `T` occurs; only `SHA-256(T || salt)` is public (selective disclosure later).
    Commit { h_commit: [u8; 32] },
    /// `C-field`: the anchor occurs, the next token is a decimal/date, and `op(value, t)` holds.
    Field { anchor: Vec<u8>, op: FieldOp },
}

/// The public comparator of a `C-field` claim. Thresholds keep their decimal/date spelling.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum FieldOp {
    Eq(String),
    Ge(String),
    Le(String),
    InRange(String, String),
}

/// Private claim parameters (never committed).
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize, Default)]
pub struct ClaimWitness {
    /// `T` for [`Claim::SubstringHidden`] and [`Claim::Commit`].
    pub text: Option<Vec<u8>>,
    /// `salt` for [`Claim::Commit`].
    pub salt: Option<Vec<u8>>,
}

/// Where a satisfied claim sits in the page text (the lint checks the producing operators).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Match {
    pub start: usize,
    pub end: usize,
}

/// Evaluate `claim` against `page_text`. `Ok(Match)` or a typed reject.
pub fn check(claim: &Claim, w: &ClaimWitness, page_text: &str) -> Result<Match> {
    match claim {
        Claim::Substring { text } => match_str(page_text, text, Code::ClaimMismatch),
        Claim::SubstringHidden { h_text } => {
            let t = w
                .text
                .as_deref()
                .ok_or_else(|| crate::error::Error::new(Code::MalformedInput, "the witness has no hidden claim text"))?;
            if crate::hash::sha256(t) != *h_text {
                bail!(Code::MalformedInput, "SHA-256(T) of the witness text is not h_text");
            }
            match_str(page_text, t, Code::ClaimMismatch)
        }
        Claim::Commit { h_commit } => {
            let t = w
                .text
                .as_deref()
                .ok_or_else(|| crate::error::Error::new(Code::MalformedInput, "the witness has no committed text"))?;
            let salt = w
                .salt
                .as_deref()
                .ok_or_else(|| crate::error::Error::new(Code::MalformedInput, "the witness has no salt"))?;
            let mut parts: Vec<&[u8]> = Vec::with_capacity(2);
            parts.push(t);
            parts.push(salt);
            if crate::hash::sha256_parts(&parts) != *h_commit {
                bail!(Code::MalformedInput, "SHA-256(T || salt) of the witness is not h_commit");
            }
            match_str(page_text, t, Code::ClaimMismatch)
        }
        Claim::Field { anchor, op } => check_field(page_text, anchor, op),
    }
}

fn match_str(page_text: &str, needle: &[u8], code: Code) -> Result<Match> {
    if needle.is_empty() {
        bail!(Code::MalformedInput, "an empty claim text can never be checked");
    }
    let hay = page_text.as_bytes();
    match find(hay, needle) {
        Some(start) => Ok(Match { start, end: start + needle.len() }),
        None => Err(crate::error::Error::new(
            code,
            format!("the claim text does not occur in the page text ({} bytes)", needle.len()),
        )),
    }
}

fn find(hay: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || needle.len() > hay.len() {
        return None;
    }
    hay.windows(needle.len()).position(|w| w == needle)
}

/// `C-field`: try every occurrence of the anchor; the claim holds if one occurrence's next token
/// parses and satisfies `op`.
fn check_field(page_text: &str, anchor: &[u8], op: &FieldOp) -> Result<Match> {
    if anchor.is_empty() {
        bail!(Code::MalformedInput, "an empty C-field anchor can never be checked");
    }
    let hay = page_text.as_bytes();
    let threshold = op.thresholds();
    let mut saw_anchor = false;
    let mut saw_value = false;
    let mut start = 0;
    while let Some(rel) = find(&hay[start..], anchor) {
        let at = start + rel;
        start = at + 1;
        saw_anchor = true;
        let mut p = at + anchor.len();
        while p < hay.len() && (hay[p] as char).is_whitespace() {
            p += 1;
        }
        let tok_start = p;
        while p < hay.len() && !(hay[p] as char).is_whitespace() {
            p += 1;
        }
        if tok_start == p {
            continue;
        }
        let token = &hay[tok_start..p];
        let Some(value) = Value::parse(token) else { continue };
        saw_value = true;
        if value.satisfies(op, &threshold) == Some(true) {
            return Ok(Match { start: at, end: p });
        }
    }
    if !saw_anchor {
        bail!(Code::ClaimMismatch, "the C-field anchor does not occur in the page text");
    }
    if !saw_value {
        bail!(Code::FieldValueMissing, "no token after the anchor matches the decimal or date grammar");
    }
    bail!(Code::FieldPredicateFalse, "the value after the anchor does not satisfy the predicate");
}

/// A parsed C-field value: a fixed-point decimal or a calendar date.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Value {
    Decimal { mantissa: i128, scale: u32 },
    /// Proleptic Gregorian ordinal day number.
    Date { days: i64 },
}

impl Value {
    /// Parse the decimal and date grammars of §5.
    pub fn parse(tok: &[u8]) -> Option<Value> {
        if let Some(v) = parse_decimal(tok) {
            return Some(v);
        }
        parse_date(tok).map(|days| Value::Date { days })
    }

    fn satisfies(&self, op: &FieldOp, thresholds: &[String]) -> Option<bool> {
        let parsed: Vec<Value> = thresholds.iter().map(|t| Value::parse(t.as_bytes())).collect::<Option<_>>()?;
        let ok = match (self, op, parsed.as_slice()) {
            // `cmp` is `None` when a decimal is compared with a date (and vice versa): the
            // predicate then cannot hold.
            (a, FieldOp::Eq(_), [b]) => a.cmp(b)? == core::cmp::Ordering::Equal,
            (a, FieldOp::Ge(_), [b]) => a.cmp(b)? != core::cmp::Ordering::Less,
            (a, FieldOp::Le(_), [b]) => a.cmp(b)? != core::cmp::Ordering::Greater,
            (a, FieldOp::InRange(_, _), [lo, hi]) => {
                a.cmp(lo)? != core::cmp::Ordering::Less && a.cmp(hi)? != core::cmp::Ordering::Greater
            }
            _ => false,
        };
        Some(ok)
    }

    fn cmp(&self, other: &Value) -> Option<core::cmp::Ordering> {
        match (self, other) {
            (Value::Decimal { mantissa: a, scale: sa }, Value::Decimal { mantissa: b, scale: sb }) => {
                let (a, b) = align(*a, *sa, *b, *sb)?;
                Some(a.cmp(&b))
            }
            (Value::Date { days: a }, Value::Date { days: b }) => Some(a.cmp(b)),
            _ => None,
        }
    }
}

fn align(a: i128, sa: u32, b: i128, sb: u32) -> Option<(i128, i128)> {
    let target = sa.max(sb);
    let a = a.checked_mul(10i128.checked_pow(target - sa)?)?;
    let b = b.checked_mul(10i128.checked_pow(target - sb)?)?;
    Some((a, b))
}

/// `[+-]?digits([.,]digits)?` with no thousands separators and at least one digit.
fn parse_decimal(tok: &[u8]) -> Option<Value> {
    let mut i = 0;
    let neg = match tok.first() {
        Some(b'-') => {
            i += 1;
            true
        }
        Some(b'+') => {
            i += 1;
            false
        }
        _ => false,
    };
    let start_digits = i;
    let mut mantissa: i128 = 0;
    while i < tok.len() && tok[i].is_ascii_digit() {
        mantissa = mantissa.checked_mul(10)?.checked_add((tok[i] - b'0') as i128)?;
        i += 1;
    }
    let int_digits = i - start_digits;
    let mut scale = 0u32;
    if i < tok.len() && (tok[i] == b'.' || tok[i] == b',') {
        i += 1;
        let frac_start = i;
        while i < tok.len() && tok[i].is_ascii_digit() {
            mantissa = mantissa.checked_mul(10)?.checked_add((tok[i] - b'0') as i128)?;
            scale += 1;
            i += 1;
            if scale > 18 {
                return None;
            }
        }
        if i == frac_start {
            return None; // "3." is not a value
        }
    }
    if int_digits == 0 || i != tok.len() {
        return None;
    }
    Some(Value::Decimal { mantissa: if neg { -mantissa } else { mantissa }, scale })
}

const MONTHS: [&str; 12] = [
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
];

/// `YYYY-MM-DD`, `DD/MM/YYYY`, `DD.MM.YYYY`, `DD-MM-YYYY` and `Month D, YYYY`.
fn parse_date(tok: &[u8]) -> Option<i64> {
    let s = core::str::from_utf8(tok).ok()?;
    let lower = s.to_ascii_lowercase();
    // Month-name forms: "July 22, 2015" / "22 July 2015" (commas optional).
    let cleaned = lower.replace(',', " ");
    let parts: Vec<&str> = cleaned.split_whitespace().collect();
    if parts.len() == 3 {
        if let Some(m) = month_number(parts[0]) {
            let d: u32 = parts[1].parse().ok()?;
            let y: i32 = parts[2].parse().ok()?;
            return days_from_civil(y, m, d);
        }
        if let Some(m) = month_number(parts[1]) {
            let d: u32 = parts[0].parse().ok()?;
            let y: i32 = parts[2].parse().ok()?;
            return days_from_civil(y, m, d);
        }
    }
    // Numeric forms.
    let sep = s.chars().find(|c| matches!(c, '-' | '/' | '.'))?;
    let fields: Vec<&str> = s.split(sep).collect();
    if fields.len() != 3 || fields.iter().any(|f| f.len() < 1 || f.len() > 4 || !f.bytes().all(|b| b.is_ascii_digit())) {
        return None;
    }
    let nums: Vec<i32> = fields.iter().map(|f| f.parse().ok()).collect::<Option<_>>()?;
    let (y, m, d) = if fields[0].len() == 4 {
        (nums[0], nums[1] as u32, nums[2] as u32)
    } else if fields[2].len() == 4 {
        (nums[2], nums[1] as u32, nums[0] as u32) // DD/MM/YYYY
    } else {
        return None;
    };
    days_from_civil(y, m, d)
}

fn month_number(name: &str) -> Option<u32> {
    for (i, m) in MONTHS.iter().enumerate() {
        if *m == name || (name.len() >= 3 && m.starts_with(name) && name.len() <= m.len()) {
            return Some(i as u32 + 1);
        }
    }
    None
}

/// Days since 1970-01-01 (Howard Hinnant's civil-from-days algorithm).
fn days_from_civil(year: i32, m: u32, d: u32) -> Option<i64> {
    if !(1..=12).contains(&m) || d < 1 || d > 31 {
        return None;
    }
    let y = year as i64 - if m <= 2 { 1 } else { 0 };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m as i64 + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146097 + doe - 719_468;
    // Reject impossible days (Feb 30 and friends).
    let (yy, mm, dd) = civil_from_days(days);
    if yy == year && mm == m && dd == d {
        Some(days)
    } else {
        None
    }
}

fn civil_from_days(z: i64) -> (i32, u32, u32) {
    let z = z + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    ((y + if m <= 2 { 1 } else { 0 }) as i32, m as u32, d as u32)
}

impl FieldOp {
    fn thresholds(&self) -> Vec<String> {
        match self {
            FieldOp::Eq(t) | FieldOp::Ge(t) | FieldOp::Le(t) => alloc::vec![t.clone()],
            FieldOp::InRange(lo, hi) => alloc::vec![lo.clone(), hi.clone()],
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PAGE: &str = "Northbridge University\nCumulative GPA 3.15 / 4.00\nIssue date 2016-07-06\nGraduation year 2016";

    fn sub(t: &str) -> Claim {
        Claim::Substring { text: t.as_bytes().to_vec() }
    }

    #[test]
    fn substring_claims() {
        let w = ClaimWitness::default();
        let m = check(&sub("Northbridge University"), &w, PAGE).unwrap();
        assert_eq!(&PAGE[m.start..m.end], "Northbridge University");
        assert_eq!(check(&sub("Northbridge  University"), &w, PAGE).unwrap_err().code, Code::ClaimMismatch);
        assert_eq!(check(&sub("University"), &w, PAGE).unwrap().start, 12);
        assert_eq!(check(&sub(""), &w, PAGE).unwrap_err().code, Code::MalformedInput);
    }

    #[test]
    fn hidden_and_committed_text() {
        let t = b"Cumulative GPA 3.15".to_vec();
        let h = Claim::SubstringHidden { h_text: crate::hash::sha256(&t) };
        let ok = ClaimWitness { text: Some(t.clone()), salt: None };
        assert!(check(&h, &ok, PAGE).is_ok());
        let bad = ClaimWitness { text: Some(b"other".to_vec()), salt: None };
        assert_eq!(check(&h, &bad, PAGE).unwrap_err().code, Code::MalformedInput);

        let salt = b"nonce-1".to_vec();
        let parts: Vec<&[u8]> = alloc::vec![&t[..], &salt[..]];
        let commit = Claim::Commit { h_commit: crate::hash::sha256_parts(&parts) };
        assert!(check(&commit, &ClaimWitness { text: Some(t.clone()), salt: Some(salt.clone()) }, PAGE).is_ok());
        let wrong_salt = ClaimWitness { text: Some(t), salt: Some(b"nonce-2".to_vec()) };
        assert_eq!(check(&commit, &wrong_salt, PAGE).unwrap_err().code, Code::MalformedInput);
    }

    #[test]
    fn field_decimal_claims() {
        let w = ClaimWitness::default();
        let ge = Claim::Field { anchor: b"Cumulative GPA".to_vec(), op: FieldOp::Ge("3.10".into()) };
        assert!(check(&ge, &w, PAGE).is_ok());
        let ge_hi = Claim::Field { anchor: b"Cumulative GPA".to_vec(), op: FieldOp::Ge("3.20".into()) };
        assert_eq!(check(&ge_hi, &w, PAGE).unwrap_err().code, Code::FieldPredicateFalse);
        let eq = Claim::Field { anchor: b"Cumulative GPA".to_vec(), op: FieldOp::Eq("3.150".into()) };
        assert!(check(&eq, &w, PAGE).is_ok());
        let range = Claim::Field { anchor: b"Cumulative GPA".to_vec(), op: FieldOp::InRange("3.0".into(), "3.15".into()) };
        assert!(check(&range, &w, PAGE).is_ok());
        let le = Claim::Field { anchor: b"Cumulative GPA".to_vec(), op: FieldOp::Le("3.15".into()) };
        assert!(check(&le, &w, PAGE).is_ok());
        // Anchor present, no value after it.
        let missing = Claim::Field { anchor: b"Northbridge University".to_vec(), op: FieldOp::Ge("1".into()) };
        assert_eq!(check(&missing, &w, PAGE).unwrap_err().code, Code::FieldValueMissing);
        // Anchor absent.
        let absent = Claim::Field { anchor: b"GPAX".to_vec(), op: FieldOp::Ge("1".into()) };
        assert_eq!(check(&absent, &w, PAGE).unwrap_err().code, Code::ClaimMismatch);
    }

    #[test]
    fn field_date_claims() {
        let w = ClaimWitness::default();
        let eq = Claim::Field { anchor: b"Issue date".to_vec(), op: FieldOp::Eq("2016-07-06".into()) };
        assert!(check(&eq, &w, PAGE).is_ok());
        let eq2 = Claim::Field { anchor: b"Issue date".to_vec(), op: FieldOp::Eq("06/07/2016".into()) };
        assert!(check(&eq2, &w, PAGE).is_ok());
        let eq3 = Claim::Field { anchor: b"Issue date".to_vec(), op: FieldOp::Eq("July 6, 2016".into()) };
        assert!(check(&eq3, &w, PAGE).is_ok());
        let before = Claim::Field { anchor: b"Issue date".to_vec(), op: FieldOp::Le("2016-12-31".into()) };
        assert!(check(&before, &w, PAGE).is_ok());
        let after = Claim::Field { anchor: b"Issue date".to_vec(), op: FieldOp::Ge("2016-08-01".into()) };
        assert_eq!(check(&after, &w, PAGE).unwrap_err().code, Code::FieldPredicateFalse);
        // A number where a date is expected never satisfies a date predicate.
        let mixed = Claim::Field { anchor: b"Graduation year".to_vec(), op: FieldOp::Eq("2016-07-06".into()) };
        assert_eq!(check(&mixed, &w, PAGE).unwrap_err().code, Code::FieldPredicateFalse);
    }

    #[test]
    fn value_grammar() {
        assert!(Value::parse(b"3.50").is_some());
        assert!(Value::parse(b"3,50").is_some());
        assert!(Value::parse(b"-12").is_some());
        assert!(Value::parse(b"+7").is_some());
        for bad in [&b"3."[..], b".5", b"3.5.1", b"1,234,567", b"3.5%", b"", b"abc"] {
            assert!(Value::parse(bad).is_none(), "{:?}", core::str::from_utf8(bad));
        }
        assert_eq!(Value::parse(b"2016-02-30"), None); // impossible date
        assert_eq!(Value::parse(b"2015-07-22"), Value::parse(b"22/07/2015"));
        assert_eq!(Value::parse(b"July 22, 2015"), Value::parse(b"2015-07-22"));
    }
}
