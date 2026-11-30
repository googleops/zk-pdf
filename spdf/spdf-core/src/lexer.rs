//! Strict PDF lexer over a byte slice, with byte positions.
//!
//! Everything the strict reader parses goes through this module, so the strictness rules live
//! in one place: exact tokens, no recovery, duplicate dictionary keys rejected, bounded nesting.

use crate::error::{Code, Error, Result};
use crate::bail;
use crate::object::{Dict, Object};
use alloc::string::String;
use alloc::vec::Vec;

/// Maximum nesting depth of arrays/dictionaries.
pub const MAX_NESTING: u32 = 32;
/// Maximum length of a single string.
pub const MAX_TOKEN_LEN: usize = 1 << 24;

#[inline]
pub fn is_ws(b: u8) -> bool {
    matches!(b, 0 | 9 | 10 | 12 | 13 | 32)
}

#[inline]
pub fn is_delim(b: u8) -> bool {
    matches!(b, b'(' | b')' | b'<' | b'>' | b'[' | b']' | b'{' | b'}' | b'/' | b'%')
}

#[inline]
pub fn is_regular(b: u8) -> bool {
    !is_ws(b) && !is_delim(b)
}

#[inline]
pub fn is_eol(b: u8) -> bool {
    b == b'\n' || b == b'\r'
}

fn malformed(detail: String) -> Error {
    Error::new(Code::ObjectMalformed, detail)
}

/// 10^k as an exactly rounded `f64`. Powers up to 10^22 are exactly representable
/// (5^22 < 2^53); the table keeps the common scale exact, larger exponents fall back to `powi`.
#[inline]
fn pow10(k: u32) -> f64 {
    const EXACT: [f64; 23] = [
        1.0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15,
        1e16, 1e17, 1e18, 1e19, 1e20, 1e21, 1e22,
    ];
    match EXACT.get(k as usize) {
        Some(&p) => p,
        None => 10f64.powi(k as i32),
    }
}

/// An indirect object header + body as it sits in `S`.
#[derive(Debug, Clone)]
pub struct RawObject {
    pub num: u32,
    pub gen: u32,
    /// `Some` for a stream: the stream dictionary.
    pub dict: Option<Dict>,
    /// `None` for streams (use `dict`), otherwise the body.
    /// `None` for streams (use `dict`), otherwise the body.
    pub body: Option<Object>,
    /// Offset right after the body (before any whitespace or `stream` keyword).
    pub body_end: usize,
    pub stream_data_start: Option<usize>,
}

pub struct Lexer<'a> {
    pub data: &'a [u8],
    pub pos: usize,
    depth: u32,
}

impl<'a> Lexer<'a> {
    pub fn new(data: &'a [u8], pos: usize) -> Self {
        Lexer { data, pos, depth: 0 }
    }

    #[inline]
    pub fn eof(&mut self) -> bool {
        self.skip_ws();
        self.pos >= self.data.len()
    }

    /// Skip whitespace and comments (PDF 7.2.3).
    pub fn skip_ws(&mut self) {
        let d = self.data;
        let mut p = self.pos;
        while p < d.len() {
            let b = d[p];
            if is_ws(b) {
                p += 1;
            } else if b == b'%' {
                p += 1;
                while p < d.len() && !is_eol(d[p]) {
                    p += 1;
                }
            } else {
                break;
            }
        }
        self.pos = p;
    }

    /// Next significant byte without consuming it.
    pub fn peek(&mut self) -> Option<u8> {
        self.skip_ws();
        self.data.get(self.pos).copied()
    }

    /// The upcoming run of regular characters (a keyword or number), without consuming it.
    pub fn peek_run(&mut self) -> &'a [u8] {
        self.skip_ws();
        let start = self.pos;
        let mut p = start;
        while p < self.data.len() && is_regular(self.data[p]) {
            p += 1;
        }
        &self.data[start..p]
    }

    /// Consume `kw` only if the next token is exactly that keyword. Returns whether it did.
    pub fn consume_keyword(&mut self, kw: &[u8]) -> bool {
        self.skip_ws();
        let end = self.pos + kw.len();
        if self.data[self.pos..].starts_with(kw) && (end >= self.data.len() || !is_regular(self.data[end])) {
            self.pos = end;
            true
        } else {
            false
        }
    }

    pub fn expect_keyword(&mut self, kw: &[u8]) -> Result<()> {
        if self.consume_keyword(kw) {
            Ok(())
        } else {
            let got = self.peek_run();
            bail!(
                Code::ObjectMalformed,
                "expected keyword `{}` at offset {}, found `{}`",
                String::from_utf8_lossy(kw),
                self.pos,
                String::from_utf8_lossy(&got[..got.len().min(24)])
            )
        }
    }

    /// Parse one non-negative integer.
    pub fn parse_uint(&mut self) -> Result<u64> {
        self.skip_ws();
        let start = self.pos;
        let d = self.data;
        let mut p = start;
        if p < d.len() && d[p] == b'+' {
            p += 1;
        }
        let digits_start = p;
        let mut v: u64 = 0;
        while p < d.len() && d[p].is_ascii_digit() {
            v = v
                .checked_mul(10)
                .and_then(|v| v.checked_add((d[p] - b'0') as u64))
                .ok_or_else(|| malformed(alloc::format!("integer overflow at offset {start}")))?;
            p += 1;
        }
        if p == digits_start {
            bail!(Code::ObjectMalformed, "expected a non-negative integer at offset {start}");
        }
        self.pos = p;
        Ok(v)
    }

    /// Parse one number; resolves `n g R` lookahead into [`Object::Ref`].
    fn parse_number(&mut self) -> Result<Object> {
        let start = self.pos;
        let d = self.data;
        let mut p = start;
        if p < d.len() && (d[p] == b'+' || d[p] == b'-') {
            p += 1;
        }
        let mut int_digits = 0usize;
        while p < d.len() && d[p].is_ascii_digit() {
            p += 1;
            int_digits += 1;
        }
        let mut frac_digits = 0usize;
        let mut is_real = false;
        if p < d.len() && d[p] == b'.' {
            is_real = true;
            p += 1;
            while p < d.len() && d[p].is_ascii_digit() {
                p += 1;
                frac_digits += 1;
            }
        }
        if int_digits + frac_digits == 0 {
            bail!(Code::ObjectMalformed, "malformed number at offset {start}");
        }
        if !is_real {
            let mut v: i64 = 0;
            for &c in &d[start..p] {
                if c.is_ascii_digit() {
                    v = v
                        .checked_mul(10)
                        .and_then(|v| v.checked_add((c - b'0') as i64))
                        .ok_or_else(|| malformed(alloc::format!("integer overflow at offset {start}")))?;
                }
            }
            if d[start] == b'-' {
                v = -v;
            }
            self.pos = p;
            // Indirect reference `n g R`.
            if v >= 0 {
                let after_n = p;
                let g = self.parse_uint();
                let is_ref = g.is_ok() && self.consume_keyword(b"R");
                if is_ref {
                    return Ok(Object::Ref(v as u32, g.unwrap() as u32));
                }
                self.pos = after_n;
            }
            return Ok(Object::Int(v));
        }
        // Real (exponent notation is not PDF syntax). At most 18 significant digits fit the
        // i64 mantissa and cover f64 precision; further integer digits scale the value by a
        // power of ten, further fractional digits are below f64 precision and are dropped.
        let mut mantissa: i64 = 0;
        let mut sig_digits: u32 = 0;
        let mut int_scale: u32 = 0;
        let mut frac_digits: u32 = 0;
        let mut seen_dot = false;
        for &c in &d[start..p] {
            if c == b'.' {
                seen_dot = true;
            } else if c.is_ascii_digit() {
                let digit = (c - b'0') as i64;
                if !seen_dot {
                    if sig_digits < 18 && (sig_digits > 0 || digit != 0) {
                        mantissa = mantissa * 10 + digit;
                        sig_digits += 1;
                    } else if sig_digits > 0 {
                        int_scale += 1;
                    }
                } else if sig_digits < 18 && (sig_digits > 0 || digit != 0) {
                    mantissa = mantissa * 10 + digit;
                    sig_digits += 1;
                    frac_digits += 1;
                } else if sig_digits == 0 {
                    // A leading fractional zero only positions the decimal point.
                    frac_digits += 1;
                }
            }
        }
        let mut value = mantissa as f64;
        let exp = int_scale as i64 - frac_digits as i64;
        if exp > 0 {
            value *= pow10(exp as u32);
        } else if exp < 0 {
            value /= pow10(exp.unsigned_abs() as u32);
        }
        if d[start] == b'-' {
            value = -value;
        }
        self.pos = p;
        Ok(Object::Real(value))
    }

    /// Parse a literal or hex string.
    pub fn parse_string(&mut self) -> Result<Object> {
        self.skip_ws();
        match self.data.get(self.pos) {
            Some(b'(') => self.parse_literal_string(),
            Some(b'<') if self.data.get(self.pos + 1) != Some(&b'<') => self.parse_hex_string(),
            _ => bail!(Code::ObjectMalformed, "expected a string at offset {}", self.pos),
        }
    }

    fn parse_literal_string(&mut self) -> Result<Object> {
        let d = self.data;
        let start = self.pos;
        let mut p = start + 1;
        let mut depth: u32 = 1;
        let mut out: Vec<u8> = Vec::new();
        while p < d.len() {
            let b = d[p];
            match b {
                b'\\' => {
                    p += 1;
                    let Some(&e) = d.get(p) else { break };
                    match e {
                        b'n' => out.push(b'\n'),
                        b'r' => out.push(b'\r'),
                        b't' => out.push(b'\t'),
                        b'b' => out.push(8),
                        b'f' => out.push(12),
                        b'(' | b')' | b'\\' => out.push(e),
                        b'\r' => {
                            p += 1;
                            if d.get(p) == Some(&b'\n') {
                                p += 1;
                            }
                            continue;
                        }
                        b'\n' => {
                            p += 1;
                            continue;
                        }
                        b'0'..=b'7' => {
                            let mut v = 0u32;
                            let mut n = 0;
                            while n < 3 && p < d.len() && (b'0'..=b'7').contains(&d[p]) {
                                v = v * 8 + (d[p] - b'0') as u32;
                                p += 1;
                                n += 1;
                            }
                            out.push(v as u8);
                            continue;
                        }
                        other => out.push(other),
                    }
                    p += 1;
                }
                b'(' => {
                    depth += 1;
                    out.push(b'(');
                    p += 1;
                }
                b')' => {
                    depth -= 1;
                    if depth == 0 {
                        self.pos = p + 1;
                        return Ok(Object::String(out));
                    }
                    out.push(b')');
                    p += 1;
                }
                b'\r' => {
                    // CR and CRLF read as LF inside strings.
                    out.push(b'\n');
                    p += 1;
                    if d.get(p) == Some(&b'\n') {
                        p += 1;
                    }
                }
                _ => {
                    out.push(b);
                    p += 1;
                }
            }
            if out.len() > MAX_TOKEN_LEN {
                bail!(Code::LimitExceeded, "string longer than {MAX_TOKEN_LEN} bytes at offset {start}");
            }
        }
        bail!(Code::ObjectMalformed, "unterminated string starting at offset {start}");
    }

    fn parse_hex_string(&mut self) -> Result<Object> {
        let d = self.data;
        let start = self.pos;
        let mut p = start + 1;
        let mut out: Vec<u8> = Vec::new();
        let mut nibble: Option<u8> = None;
        while p < d.len() {
            let b = d[p];
            if b == b'>' {
                if let Some(hi) = nibble {
                    out.push(hi << 4);
                }
                self.pos = p + 1;
                return Ok(Object::String(out));
            }
            if is_ws(b) {
                p += 1;
                continue;
            }
            let v = match b {
                b'0'..=b'9' => b - b'0',
                b'a'..=b'f' => b - b'a' + 10,
                b'A'..=b'F' => b - b'A' + 10,
                _ => bail!(Code::ObjectMalformed, "invalid hex digit 0x{b:02x} in string at offset {p}"),
            };
            if let Some(hi) = nibble.take() {
                out.push(hi << 4 | v);
            } else {
                nibble = Some(v);
            }
            p += 1;
            if out.len() > MAX_TOKEN_LEN {
                bail!(Code::LimitExceeded, "hex string longer than {MAX_TOKEN_LEN} bytes");
            }
        }
        bail!(Code::ObjectMalformed, "unterminated hex string starting at offset {start}");
    }

    fn parse_name(&mut self) -> Result<Object> {
        let d = self.data;
        let start = self.pos;
        let mut p = start + 1;
        let mut out: Vec<u8> = Vec::new();
        while p < d.len() && is_regular(d[p]) {
            if d[p] == b'#' {
                let hex = |c: u8| (c as char).to_digit(16);
                match (d.get(p + 1).and_then(|c| hex(*c)), d.get(p + 2).and_then(|c| hex(*c))) {
                    (Some(hi), Some(lo)) => {
                        out.push((hi * 16 + lo) as u8);
                        p += 3;
                        continue;
                    }
                    _ => bail!(Code::ObjectMalformed, "invalid name escape at offset {p}"),
                }
            }
            out.push(d[p]);
            p += 1;
        }
        if out.len() > 4096 {
            bail!(Code::LimitExceeded, "name longer than 4096 bytes at offset {start}");
        }
        self.pos = p;
        Ok(Object::Name(out))
    }

    fn parse_array(&mut self) -> Result<Object> {
        self.pos += 1; // '['
        self.depth += 1;
        if self.depth > MAX_NESTING {
            bail!(Code::DepthExceeded, "array nesting deeper than {MAX_NESTING}");
        }
        let mut items = Vec::new();
        loop {
            match self.peek() {
                None => bail!(Code::ObjectMalformed, "unterminated array"),
                Some(b']') => {
                    self.pos += 1;
                    break;
                }
                Some(_) => items.push(self.parse_object()?),
            }
            if items.len() > (1 << 20) {
                bail!(Code::LimitExceeded, "array with more than 2^20 items");
            }
        }
        self.depth -= 1;
        Ok(Object::Array(items))
    }

    fn parse_dict(&mut self) -> Result<Dict> {
        self.pos += 2; // '<<'
        self.depth += 1;
        if self.depth > MAX_NESTING {
            bail!(Code::DepthExceeded, "dictionary nesting deeper than {MAX_NESTING}");
        }
        let mut dict = Dict::new();
        loop {
            let b = self.peek().ok_or_else(|| malformed("unterminated dictionary".into()))?;
            if b == b'>' {
                if self.data.get(self.pos + 1) == Some(&b'>') {
                    self.pos += 2;
                    break;
                }
                bail!(Code::ObjectMalformed, "single '>' inside a dictionary at offset {}", self.pos);
            }
            if b != b'/' {
                bail!(
                    Code::ObjectMalformed,
                    "expected a name key at offset {}, found byte 0x{b:02x}",
                    self.pos
                );
            }
            let key = match self.parse_name()? {
                Object::Name(n) => n,
                _ => unreachable!(),
            };
            let value = self.parse_object()?;
            if dict.contains(&key) {
                bail!(
                    Code::DictDuplicateKey,
                    "duplicate key /{} in dictionary at offset {}",
                    String::from_utf8_lossy(&key),
                    self.pos
                );
            }
            dict.push(key, value);
            if dict.entries().len() > (1 << 16) {
                bail!(Code::LimitExceeded, "dictionary with more than 2^16 entries");
            }
        }
        self.depth -= 1;
        Ok(dict)
    }

    /// Parse any object. Keywords other than `true`/`false`/`null` are rejected.
    pub fn parse_object(&mut self) -> Result<Object> {
        let b = self
            .peek()
            .ok_or_else(|| malformed(alloc::format!("unexpected end of input at offset {}", self.data.len())))?;
        match b {
            b'/' => self.parse_name(),
            b'(' => self.parse_literal_string(),
            b'<' => {
                if self.data.get(self.pos + 1) == Some(&b'<') {
                    Ok(Object::Dict(self.parse_dict()?))
                } else {
                    self.parse_hex_string()
                }
            }
            b'[' => self.parse_array(),
            b']' | b'>' => bail!(Code::ObjectMalformed, "unexpected `{:?}` at offset {}", b as char, self.pos),
            b'0'..=b'9' | b'+' | b'-' | b'.' => self.parse_number(),
            _ => {
                let run = self.peek_run();
                let run_start = self.pos;
                match run {
                    b"true" => {
                        self.pos = run_start + 4;
                        Ok(Object::Bool(true))
                    }
                    b"false" => {
                        self.pos = run_start + 5;
                        Ok(Object::Bool(false))
                    }
                    b"null" => {
                        self.pos = run_start + 4;
                        Ok(Object::Null)
                    }
                    other => bail!(
                        Code::ObjectMalformed,
                        "unexpected token `{}` at offset {}",
                        String::from_utf8_lossy(&other[..other.len().min(24)]),
                        run_start
                    ),
                }
            }
        }
    }
}

/// Parse `n g obj <object>` at `pos`. A following `stream` keyword is recorded, not read.
pub fn parse_indirect(data: &[u8], pos: usize) -> Result<RawObject> {
    let mut lx = Lexer::new(data, pos);
    let num = lx.parse_uint()? as u32;
    let gen = lx.parse_uint()? as u32;
    lx.expect_keyword(b"obj")?;
    let body = lx.parse_object()?;
    let body_end = lx.pos;
    if lx.consume_keyword(b"stream") {
        let dict = match body {
            Object::Dict(d) => d,
            _ => bail!(Code::ObjectMalformed, "`stream` follows a non-dictionary in object {num} {gen}"),
        };
        // `stream` is followed by CRLF or LF (a lone CR is tolerated); the data starts after it.
        let mut p = lx.pos;
        if data.get(p) == Some(&b'\r') {
            p += 1;
        }
        if data.get(p) == Some(&b'\n') {
            p += 1;
        }
        return Ok(RawObject { num, gen, dict: Some(dict), body: None, body_end, stream_data_start: Some(p) });
    }
    Ok(RawObject { num, gen, dict: None, body: Some(body), body_end, stream_data_start: None })
}

/// Byte span of the value of `wanted` inside the dictionary that starts at `dict_pos` (`<<`).
/// The span starts at the value's first byte and ends right after its last byte.
pub fn dict_value_span(data: &[u8], dict_pos: usize, wanted: &[u8]) -> Result<Option<(usize, usize)>> {
    let mut lx = Lexer::new(data, dict_pos);
    if data.get(dict_pos) != Some(&b'<') || data.get(dict_pos + 1) != Some(&b'<') {
        bail!(Code::ObjectMalformed, "no dictionary at offset {dict_pos}");
    }
    lx.pos = dict_pos + 2;
    loop {
        let b = lx.peek().ok_or_else(|| malformed("unterminated dictionary".into()))?;
        if b == b'>' {
            return Ok(None);
        }
        if b != b'/' {
            bail!(Code::ObjectMalformed, "malformed dictionary at offset {}", lx.pos);
        }
        let key = match lx.parse_name()? {
            Object::Name(n) => n,
            _ => unreachable!(),
        };
        lx.skip_ws();
        let vstart = lx.pos;
        lx.parse_object()?;
        if key == wanted {
            return Ok(Some((vstart, lx.pos)));
        }
    }
}
