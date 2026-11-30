//! Q2 fuzz findings `q2-f1` (real mantissa overflow) and `q2-f2` (classic xref offset
//! overflow), reconstructed as small synthetic inputs, plus boundary and property tests for
//! the three digit-accumulation sites.

use spdf_core::cms::ber::oid_content;
use spdf_core::error::Code;
use spdf_core::lexer::Lexer;
use spdf_core::object::Object;
use spdf_core::resolver::Reader;
use spdf_core::xref::{Entry, Xref};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::str::FromStr;

/// `spdf/fuzz/artifacts/f2_resolver/minimized-from-9d45ec16…` (60 bytes, sha256 `2b31b0dd…`).
const LEXER_REPRO: &[u8] =
    b"%PDF-1.3\n%\xba\xdf\xac\xe0\n3 0 obj 666666666666666661.89]>\nstartxref9 bl";

/// `experiments/q2-fuzz/work/crashes/manual/crash-6d336d2c…` (151 bytes, sha256 `0b5665b8…`).
const XREF_REPRO: &[u8] = b"%PDF-1.3\n1 0 obj\n<< /Type /Catalog >>\nendobj\nxref\n0 1\n0000000000 65535 f \n1 1\n8000042029 00000 n \ntrailer\n<< /Size 2 /Root 1 0 R >>\nstartxref\n45\n%%EOF\n";

fn bits(a: f64) -> u64 {
    a.to_bits()
}

fn ulp_distance(a: f64, b: f64) -> u64 {
    if a == b {
        return 0;
    }
    if a.is_nan() || b.is_nan() {
        return u64::MAX;
    }
    a.abs().to_bits().abs_diff(b.abs().to_bits())
}

fn parse_real(token: &[u8]) -> f64 {
    let mut lx = Lexer::new(token, 0);
    match lx.parse_object().expect("a real token parses") {
        Object::Real(v) => v,
        other => panic!("{}: expected a real, got {other:?}", String::from_utf8_lossy(token)),
    }
}

/// The pre-fix algorithm, for the tokens where it cannot overflow (≤18 accumulated digits).
fn old_real(token: &[u8]) -> f64 {
    let mut mantissa: i64 = 0;
    let mut frac_scale: i64 = 1;
    let mut seen_dot = false;
    for &c in token {
        if c == b'.' {
            seen_dot = true;
        } else if c.is_ascii_digit() {
            if seen_dot {
                if frac_scale < 1_000_000_000 {
                    mantissa = mantissa * 10 + (c - b'0') as i64;
                    frac_scale *= 10;
                }
            } else {
                mantissa = mantissa * 10 + (c - b'0') as i64;
            }
        }
    }
    let mut value = mantissa as f64 / frac_scale as f64;
    if token.first() == Some(&b'-') {
        value = -value;
    }
    value
}

#[test]
fn q2_f1_lexer_real_repro_parses_correctly() {
    assert_eq!(LEXER_REPRO.len(), 60);
    let token = b"666666666666666661.89";
    let got = parse_real(token);
    let want = f64::from_str("666666666666666661.89").unwrap();
    assert!(ulp_distance(got, want) <= 10, "{got} vs {want}");

    // The f2 resolver path reads the same token out of the 60-byte file (startxref=9).
    let gap = (LEXER_REPRO.len(), LEXER_REPRO.len());
    assert!(Xref::build(LEXER_REPRO, 9, gap).is_err());
}

#[test]
fn q2_f2_classic_xref_offset_overflow_is_rejected() {
    assert_eq!(XREF_REPRO.len(), 151);
    let gap = (XREF_REPRO.len(), XREF_REPRO.len());
    let xref = Xref::build(XREF_REPRO, 45, gap).expect("the table parses lazily");
    assert_eq!(xref.root().unwrap(), (1, 0));
    let mut reader = Reader::new(XREF_REPRO, gap, xref);
    let err = reader.get_ref((1, 0)).unwrap_err();
    assert_eq!(err.code, Code::XrefSectionMalformed, "{err}");
}

fn classic_table(off: &str, gen: &str) -> Vec<u8> {
    let mut s = b"xref\n0 2\n0000000000 65535 f \n".to_vec();
    s.extend_from_slice(format!("{off:0>10} {gen:0>5} n \n").as_bytes());
    s.extend_from_slice(b"trailer\n<< /Size 2 /Root 1 0 R >>\n");
    s
}

fn locate_first(s: &[u8]) -> spdf_core::Result<Option<Entry>> {
    let gap = (s.len(), s.len());
    Xref::build(s, 0, gap)?.locate(1)
}

#[test]
fn xref_offset_and_generation_u32_boundaries() {
    let max = classic_table("4294967295", "65535");
    assert_eq!(locate_first(&max).unwrap(), Some(Entry::Direct { off: u32::MAX, gen: 65535 }));

    for off in ["4294967296", "8000042029", "9999999999"] {
        let s = classic_table(off, "00000");
        assert_eq!(locate_first(&s).unwrap_err().code, Code::XrefSectionMalformed, "offset {off}");
    }

    // The generation field is five digits wide, so every legal field fits u32.
    let gen = classic_table("0000000000", "99999");
    assert_eq!(locate_first(&gen).unwrap(), Some(Entry::Direct { off: 0, gen: 99999 }));
}

#[test]
fn ber_oid_arc_u32_boundaries() {
    let (buf, len) = oid_content("1.1.4294967295");
    assert_eq!(&buf[..len], &[0x29, 0x8F, 0xFF, 0xFF, 0xFF, 0x7F]);

    let overflow = catch_unwind(AssertUnwindSafe(|| oid_content("1.1.4294967296")));
    assert!(overflow.is_err(), "an OID arc past u32::MAX must be malformed");
}

#[test]
fn lexer_integer_boundaries_stay_exact() {
    let mut lx = Lexer::new(b"9223372036854775807", 0);
    assert_eq!(lx.parse_object().unwrap(), Object::Int(i64::MAX));
    let mut lx = Lexer::new(b"9223372036854775808", 0);
    assert_eq!(lx.parse_object().unwrap_err().code, Code::ObjectMalformed);
    let mut lx = Lexer::new(b"18446744073709551615", 0);
    assert_eq!(lx.parse_uint().unwrap(), u64::MAX);
    let mut lx = Lexer::new(b"18446744073709551616", 0);
    assert_eq!(lx.parse_uint().unwrap_err().code, Code::ObjectMalformed);
}

/// The prescribed rule: ≤18 significant digits are accumulated, further integer digits scale,
/// further fractional digits are dropped; the result tracks `str::parse::<f64>` to ≤10 ulp.
#[test]
fn random_real_tokens_match_str_parse() {
    use rand::rngs::StdRng;
    use rand::{Rng, SeedableRng};
    let mut rng = StdRng::seed_from_u64(0x7132_0f10_0f10_0002);
    for _ in 0..10_000 {
        let n = rng.gen_range(1..=40usize);
        let mut digits = String::with_capacity(n);
        for _ in 0..n {
            digits.push((b'0' + rng.gen_range(0..10u8)) as char);
        }
        let dot = rng.gen_range(0..=n);
        let mut token = String::with_capacity(n + 2);
        match rng.gen_range(0..3u8) {
            0 => token.push('-'),
            1 => token.push('+'),
            _ => {}
        }
        token.push_str(&digits[..dot]);
        token.push('.');
        token.push_str(&digits[dot..]);

        let got = parse_real(token.as_bytes());
        let want = f64::from_str(&token).unwrap_or_else(|e| panic!("{token}: {e}"));
        let d = ulp_distance(got, want);
        assert!(d <= 10, "{token}: got {got} ({:#x}), want {want} ({:#x}), {d} ulp", bits(got), bits(want));
    }
}

/// Tokens the old algorithm accumulated in full (≤18 digits, ≤9 fractional) must keep their
/// exact old value, bit for bit. This covers the "no behaviour change" rule.
#[test]
fn short_real_tokens_are_byte_identical_to_the_old_parser() {
    use rand::rngs::StdRng;
    use rand::{Rng, SeedableRng};
    let mut rng = StdRng::seed_from_u64(0x7132_0f10_0f10_0001);
    let mut checked = 0usize;
    while checked < 2_000 {
        let n = rng.gen_range(1..=18usize);
        let mut digits = String::with_capacity(n);
        for _ in 0..n {
            digits.push((b'0' + rng.gen_range(0..10u8)) as char);
        }
        let dot = rng.gen_range(0..=n);
        if n - dot > 9 {
            continue;
        }
        let mut token = String::with_capacity(n + 2);
        if rng.gen_bool(0.5) {
            token.push('-');
        }
        token.push_str(&digits[..dot]);
        token.push('.');
        token.push_str(&digits[dot..]);
        let got = parse_real(token.as_bytes());
        let old = old_real(token.as_bytes());
        assert_eq!(bits(got), bits(old), "{token}: {got} vs old {old}");
        checked += 1;
    }
}
