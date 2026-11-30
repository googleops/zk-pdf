//! Minimal PEM (certificate) reader: base64 between the BEGIN/END lines.

use spdf_core::error::{Code, Error, Result};

/// Decode the first `BEGIN CERTIFICATE` block of `text` (or accept raw DER bytes).
pub fn certificate_der(input: &[u8]) -> Result<Vec<u8>> {
    if input.starts_with(b"-----BEGIN") {
        let text = core::str::from_utf8(input)
            .map_err(|_| Error::new(Code::MalformedInput, "the PEM file is not UTF-8"))?;
        let mut b64 = String::new();
        let mut in_block = false;
        for line in text.lines() {
            if line.contains("BEGIN CERTIFICATE") {
                in_block = true;
            } else if line.contains("END CERTIFICATE") {
                break;
            } else if in_block {
                b64.extend(line.chars().filter(|c| !c.is_whitespace()));
            }
        }
        if b64.is_empty() {
            return Err(Error::new(Code::MalformedInput, "no CERTIFICATE block in the PEM file"));
        }
        base64_decode(&b64)
    } else {
        Ok(input.to_vec())
    }
}

/// Standard base64 (padded or not).
pub fn base64_decode(s: &str) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(s.len() * 3 / 4);
    let mut acc = 0u32;
    let mut bits = 0u32;
    for c in s.bytes() {
        if c == b'=' {
            break;
        }
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            _ => return Err(Error::new(Code::MalformedInput, "invalid base64 character")),
        };
        acc = (acc << 6) | v as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
        }
    }
    Ok(out)
}
