//! Stream filters (spec §4 X3/X6: "Filters are applied as declared"; "an unsupported filter" rejects).
//!
//! Supported: `FlateDecode`, `ASCIIHexDecode`, `ASCII85Decode`, `RunLengthDecode`, `LZWDecode`,
//! each optionally followed by a PNG predictor (10–15) from `/DecodeParms`. TIFF predictor 2 and
//! Crypt filters are not supported. Every decode is bounded by [`MAX_DECODED_LEN`].

use crate::bail;
use crate::error::{Code, Error, Result};
use crate::object::{Dict, Object};
use alloc::format;
use alloc::string::{String, ToString};
use alloc::vec;
use alloc::vec::Vec;

/// `/DecodeParms` of one filter, with PDF defaults.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DecodeParms {
    /// 1 = no predictor, 2 = TIFF predictor (unsupported), 10–15 = PNG predictors.
    pub predictor: i64,
    pub colors: i64,
    pub bits_per_component: i64,
    pub columns: i64,
    /// `LZWDecode` only (PDF default 1).
    pub early_change: i64,
}

impl Default for DecodeParms {
    fn default() -> Self {
        DecodeParms { predictor: 1, colors: 1, bits_per_component: 8, columns: 1, early_change: 1 }
    }
}

impl DecodeParms {
    /// Read the keys from a `/DecodeParms` dictionary (absent keys take their PDF default).
    pub fn from_dict(d: &Dict) -> DecodeParms {
        let int = |key: &str, default: i64| match d.get_present(key) {
            Some(Object::Int(v)) => *v,
            _ => default,
        };
        DecodeParms {
            predictor: int("/Predictor", 1),
            colors: int("/Colors", 1),
            bits_per_component: int("/BitsPerComponent", 8),
            columns: int("/Columns", 1),
            early_change: int("/EarlyChange", 1),
        }
    }
}

/// Upper bound on any decoded stream (guards the guest's memory).
pub const MAX_DECODED_LEN: usize = 64 * 1024 * 1024;

/// Whether `name` is a filter this reader can apply.
pub fn is_supported(name: &[u8]) -> bool {
    matches!(name, b"FlateDecode" | b"ASCIIHexDecode" | b"ASCII85Decode" | b"RunLengthDecode" | b"LZWDecode")
}

/// Apply one filter to `data`, then its predictor when `parms.predictor >= 10`.
pub fn apply_filter(name: &[u8], data: &[u8], parms: Option<&DecodeParms>) -> Result<Vec<u8>> {
    let p = parms.copied().unwrap_or_default();
    // X6: an unsupported predictor rejects before any byte of the stream is decoded.
    if !matches!(p.predictor, 1 | 10..=15) {
        bail!(Code::UnsupportedFilter, "/Predictor {}", p.predictor);
    }
    let out = match name {
        b"FlateDecode" => flate(data)?,
        b"ASCIIHexDecode" => ascii_hex(data)?,
        b"ASCII85Decode" => ascii85(data)?,
        b"RunLengthDecode" => run_length(data)?,
        b"LZWDecode" => lzw(data, p.early_change != 0)?,
        other => bail!(Code::UnsupportedFilter, "/{}", String::from_utf8_lossy(other)),
    };
    if p.predictor == 1 {
        Ok(out)
    } else {
        png_unpredict(&out, &p)
    }
}

fn decode_failed(why: &str) -> Error {
    Error::new(Code::FilterDecodeFailed, why.to_string())
}

fn limited(len: usize, what: &str) -> Result<()> {
    if len > MAX_DECODED_LEN {
        bail!(Code::LimitExceeded, "{what} output exceeds {MAX_DECODED_LEN} bytes");
    }
    Ok(())
}

// ---- FlateDecode -----------------------------------------------------------------------

fn flate(data: &[u8]) -> Result<Vec<u8>> {
    use miniz_oxide::inflate::{
        decompress_to_vec_with_limit, decompress_to_vec_zlib_with_limit, DecompressError as InflateError, TINFLStatus,
    };
    let cap = MAX_DECODED_LEN + 1;
    // Deterministic tolerance, as viewers apply: a truncated stream or a bad Adler-32 still
    // yields the bytes decoded before the defect. The output is a pure function of the signed
    // bytes, so binding and determinism are unaffected; anything else rejects.
    fn tolerant(r: core::result::Result<Vec<u8>, InflateError>) -> core::result::Result<Vec<u8>, InflateError> {
        match r {
            Ok(v) => Ok(v),
            Err(e) => match e.status {
                TINFLStatus::FailedCannotMakeProgress | TINFLStatus::Adler32Mismatch | TINFLStatus::NeedsMoreInput
                    if !e.output.is_empty() =>
                {
                    Ok(e.output)
                }
                _ => Err(e),
            },
        }
    }
    let out = match tolerant(decompress_to_vec_zlib_with_limit(data, cap)) {
        Ok(v) => v,
        Err(e) if e.status == TINFLStatus::HasMoreOutput => {
            bail!(Code::LimitExceeded, "FlateDecode output exceeds {MAX_DECODED_LEN} bytes")
        }
        Err(_) => match tolerant(decompress_to_vec_with_limit(data, cap)) {
            Ok(v) => v,
            Err(_) => return Err(decode_failed("corrupt FlateDecode stream")),
        },
    };
    limited(out.len(), "FlateDecode")?;
    Ok(out)
}

// ---- ASCIIHexDecode (7.4.2) ------------------------------------------------------------

fn ascii_hex(data: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(data.len() / 2);
    let mut nibble: Option<u8> = None;
    for (i, &b) in data.iter().enumerate() {
        if b == b'>' {
            break;
        }
        if crate::lexer::is_ws(b) {
            continue;
        }
        let v = match b {
            b'0'..=b'9' => b - b'0',
            b'a'..=b'f' => b - b'a' + 10,
            b'A'..=b'F' => b - b'A' + 10,
            _ => bail!(Code::FilterDecodeFailed, "ASCIIHexDecode: byte 0x{b:02x} at {i} is not a hex digit"),
        };
        if let Some(hi) = nibble.take() {
            out.push(hi << 4 | v);
        } else {
            nibble = Some(v);
        }
        limited(out.len(), "ASCIIHexDecode")?;
    }
    if let Some(hi) = nibble {
        out.push(hi << 4);
    }
    Ok(out)
}

// ---- ASCII85Decode (7.4.3) -------------------------------------------------------------

fn ascii85(data: &[u8]) -> Result<Vec<u8>> {
    let mut i = 0;
    if data.starts_with(b"<~") {
        i = 2;
    }
    let mut out = Vec::with_capacity(data.len() * 4 / 5);
    let mut group = [0u32; 5];
    let mut n = 0usize;
    while i < data.len() {
        let b = data[i];
        if crate::lexer::is_ws(b) {
            i += 1;
            continue;
        }
        if b == b'~' {
            if data.get(i + 1) == Some(&b'>') {
                break;
            }
            bail!(Code::FilterDecodeFailed, "ASCII85Decode: `~` not followed by `>` at byte {i}");
        }
        if b == b'z' {
            if n != 0 {
                bail!(Code::FilterDecodeFailed, "ASCII85Decode: `z` inside a group at byte {i}");
            }
            out.extend_from_slice(&[0, 0, 0, 0]);
            i += 1;
            continue;
        }
        if !(b'!'..=b'u').contains(&b) {
            bail!(Code::FilterDecodeFailed, "ASCII85Decode: byte 0x{b:02x} at {i} is out of range");
        }
        group[n] = (b - b'!') as u32;
        n += 1;
        if n == 5 {
            push_a85_group(&mut out, group, 5)?;
            n = 0;
        }
        i += 1;
    }
    if n > 0 {
        if n == 1 {
            bail!(Code::FilterDecodeFailed, "ASCII85Decode: a single-character final group");
        }
        for slot in group.iter_mut().take(5).skip(n) {
            *slot = 84;
        }
        push_a85_group(&mut out, group, n)?;
    }
    limited(out.len(), "ASCII85Decode")?;
    Ok(out)
}

fn push_a85_group(out: &mut Vec<u8>, group: [u32; 5], n: usize) -> Result<()> {
    let mut value: u64 = 0;
    for &d in &group {
        value = value * 85 + d as u64;
    }
    if value > u32::MAX as u64 {
        return Err(decode_failed("ASCII85Decode: group value exceeds 2^32 - 1"));
    }
    out.extend_from_slice(&(value as u32).to_be_bytes()[..n - 1]);
    Ok(())
}

// ---- RunLengthDecode (7.4.5) -----------------------------------------------------------

fn run_length(data: &[u8]) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(data.len() * 2);
    let mut i = 0;
    while i < data.len() {
        let len = data[i] as usize;
        i += 1;
        match len {
            128 => break,
            0..=127 => {
                let end = i + len + 1;
                if end > data.len() {
                    return Err(decode_failed("RunLengthDecode: literal run past the end of the data"));
                }
                out.extend_from_slice(&data[i..end]);
                i = end;
            }
            _ => {
                let Some(&b) = data.get(i) else {
                    return Err(decode_failed("RunLengthDecode: repeat run without a byte"));
                };
                let n = 257 - len;
                if out.len() + n > MAX_DECODED_LEN {
                    bail!(Code::LimitExceeded, "RunLengthDecode output exceeds {MAX_DECODED_LEN} bytes");
                }
                out.resize(out.len() + n, b);
                i += 1;
            }
        }
        limited(out.len(), "RunLengthDecode")?;
    }
    Ok(out)
}

// ---- LZWDecode (7.4.4) -----------------------------------------------------------------

fn lzw(data: &[u8], early_change: bool) -> Result<Vec<u8>> {
    let mut table: Vec<Vec<u8>> = Vec::with_capacity(4096);
    reset_table(&mut table);
    let mut next_code = 258usize;
    let mut width = 9u32;
    let mut prev: Option<Vec<u8>> = None;
    let mut out: Vec<u8> = Vec::with_capacity(data.len() * 2);
    let mut bit_pos = 0usize;
    let total_bits = data.len() * 8;
    let bias = if early_change { 1usize } else { 0 };
    loop {
        if bit_pos + width as usize > total_bits {
            break;
        }
        let mut code = 0u32;
        for k in 0..width {
            let bit = (data[(bit_pos + k as usize) / 8] >> (7 - (bit_pos + k as usize) % 8)) & 1;
            code = (code << 1) | bit as u32;
        }
        bit_pos += width as usize;
        let entry: Vec<u8> = match code {
            256 => {
                reset_table(&mut table);
                next_code = 258;
                width = 9;
                prev = None;
                continue;
            }
            257 => break,
            c if (c as usize) < next_code => {
                let e = table[c as usize].clone();
                if let Some(p) = &prev {
                    add_entry(&mut table, &mut next_code, [p.as_slice(), &e[..1]].concat());
                }
                e
            }
            c if c as usize == next_code => {
                let p = prev.as_ref().ok_or_else(|| decode_failed("LZWDecode: code outside the table"))?;
                let e = [p.as_slice(), &p[..1]].concat();
                add_entry(&mut table, &mut next_code, e.clone());
                e
            }
            _ => return Err(decode_failed("LZWDecode: code outside the table")),
        };
        if out.len() + entry.len() > MAX_DECODED_LEN {
            bail!(Code::LimitExceeded, "LZWDecode output exceeds {MAX_DECODED_LEN} bytes");
        }
        out.extend_from_slice(&entry);
        prev = Some(entry);
        while next_code + bias >= (1usize << width) && width < 12 {
            width += 1;
        }
    }
    Ok(out)
}

fn reset_table(table: &mut Vec<Vec<u8>>) {
    table.clear();
    for b in 0..=255u8 {
        table.push(vec![b]);
    }
    table.push(Vec::new()); // 256: clear table
    table.push(Vec::new()); // 257: end of data
}

fn add_entry(table: &mut Vec<Vec<u8>>, next_code: &mut usize, entry: Vec<u8>) {
    if *next_code < 4096 {
        table.push(entry);
        *next_code += 1;
    }
}

// ---- PNG predictors (7.4.4.4, Table 8.7) ----------------------------------------------

fn png_unpredict(data: &[u8], p: &DecodeParms) -> Result<Vec<u8>> {
    let bad = |why: &str| Error::new(Code::UnsupportedFilter, format!("/Predictor: {why}"));
    if !(1..=64).contains(&p.colors) || ![1, 2, 4, 8, 16].contains(&p.bits_per_component) || !(1..=1_000_000).contains(&p.columns) {
        return Err(bad("unsupported /Colors, /BitsPerComponent or /Columns"));
    }
    let bits = p.columns as usize * p.colors as usize * p.bits_per_component as usize;
    let bpp = (p.colors as usize * p.bits_per_component as usize).div_ceil(8);
    let row = bpp * bits.div_ceil(8).div_ceil(bpp);
    if row == 0 || row > (1 << 20) {
        return Err(bad("row length out of range"));
    }
    if data.is_empty() || data.len() % (row + 1) != 0 {
        return Err(decode_failed("PNG predictor: data length is not a multiple of the row length"));
    }
    let mut out = Vec::with_capacity(data.len() / (row + 1) * row);
    let mut prev = vec![0u8; row];
    let mut cur = vec![0u8; row];
    for line in data.chunks(row + 1) {
        let filter = line[0];
        cur.copy_from_slice(&line[1..]);
        match filter {
            0 => {}
            1 => {
                for x in bpp..row {
                    cur[x] = cur[x].wrapping_add(cur[x - bpp]);
                }
            }
            2 => {
                for x in 0..row {
                    cur[x] = cur[x].wrapping_add(prev[x]);
                }
            }
            3 => {
                for x in 0..row {
                    let left = if x >= bpp { cur[x - bpp] as u16 } else { 0 };
                    cur[x] = cur[x].wrapping_add(((left + prev[x] as u16) / 2) as u8);
                }
            }
            4 => {
                for x in 0..row {
                    let a = if x >= bpp { cur[x - bpp] as i16 } else { 0 };
                    let b = prev[x] as i16;
                    let c = if x >= bpp { prev[x - bpp] as i16 } else { 0 };
                    let (pa, pb, pc) = ((b - c).abs(), (a - c).abs(), (a + b - 2 * c).abs());
                    let pred = if pa <= pb && pa <= pc { a } else if pb <= pc { b } else { c };
                    cur[x] = cur[x].wrapping_add(pred as u8);
                }
            }
            _ => return Err(decode_failed("PNG predictor: unknown row filter type")),
        }
        out.extend_from_slice(&cur);
        core::mem::swap(&mut prev, &mut cur);
    }
    limited(out.len(), "PNG predictor")?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parms(predictor: i64, colors: i64, bpc: i64, columns: i64) -> DecodeParms {
        DecodeParms { predictor, colors, bits_per_component: bpc, columns, early_change: 1 }
    }

    #[test]
    fn flate_round_trip_zlib_and_raw_fallback() {
        let text = b"BT /F1 12 Tf (Hello world) Tj ET".repeat(50);
        let zlib = miniz_oxide::deflate::compress_to_vec_zlib(&text, 6);
        let raw = miniz_oxide::deflate::compress_to_vec(&text, 6);
        assert_eq!(flate(&zlib).unwrap(), text);
        assert_eq!(flate(&raw).unwrap(), text);
        assert_eq!(flate(b"not deflate at all").unwrap_err().code, Code::FilterDecodeFailed);
    }

    #[test]
    fn ascii_hex_vectors() {
        assert_eq!(ascii_hex(b"48656C6C6F>").unwrap(), b"Hello");
        assert_eq!(ascii_hex(b"48 65 6c 6c 6f>").unwrap(), b"Hello");
        assert_eq!(ascii_hex(b"4 86 5>").unwrap(), b"He");
        assert_eq!(ascii_hex(b"4865>").unwrap(), b"He");
        assert_eq!(ascii_hex(b"48zz>").unwrap_err().code, Code::FilterDecodeFailed);
        assert_eq!(apply_filter(b"ASCIIHexDecode", b"48656C6C6F>", None).unwrap(), b"Hello");
    }

    #[test]
    fn ascii85_vectors() {
        assert_eq!(ascii85(b"87cURD]i,\"Ebo80~>").unwrap(), b"Hello World!");
        assert_eq!(ascii85(b"<~87cURD]i,\"Ebo80~>").unwrap(), b"Hello World!");
        assert_eq!(ascii85(b"z~>").unwrap(), [0u8; 4]);
        assert_eq!(ascii85(b"87cURD]i,\"Ebo80").unwrap(), b"Hello World!"); // missing EOD tolerated
        assert_eq!(ascii85(b"87~>").unwrap(), b"H"); // partial final group
        assert_eq!(ascii85(b"8~>").unwrap_err().code, Code::FilterDecodeFailed);
        assert_eq!(ascii85(b"s8W-!~>").unwrap(), [0xFF; 4]); // 2^32 - 1 is in range
        assert_eq!(ascii85(b"s8W-*~>").unwrap_err().code, Code::FilterDecodeFailed); // 2^32 is not
        assert_eq!(apply_filter(b"ASCII85Decode", b"87cURD]i,\"Ebo80~>", None).unwrap(), b"Hello World!");
    }

    fn pack(codes: &[u32], width: u32) -> Vec<u8> {
        let mut bytes = Vec::new();
        let mut acc = 0u64;
        let mut nbits = 0u32;
        for &c in codes {
            acc = (acc << width) | c as u64;
            nbits += width;
            while nbits >= 8 {
                bytes.push((acc >> (nbits - 8)) as u8);
                nbits -= 8;
            }
        }
        if nbits > 0 {
            bytes.push((acc << (8 - nbits)) as u8);
        }
        bytes
    }

    /// Classic LZW trace: codes 65, 66, 258, 260, 257 decode to A B AB ABA.
    #[test]
    fn lzw_trace() {
        let bytes = pack(&[65, 66, 258, 260, 257], 9);
        assert_eq!(lzw(&bytes, true).unwrap(), b"ABABABA");
        assert_eq!(lzw(&bytes, false).unwrap(), b"ABABABA");
        assert_eq!(lzw(&pack(&[256, 65, 257], 9), true).unwrap(), b"A"); // clear-table code
        assert_eq!(lzw(&pack(&[300], 9), true).unwrap_err().code, Code::FilterDecodeFailed);
        assert_eq!(lzw(&pack(&[65, 66, 300], 9), true).unwrap_err().code, Code::FilterDecodeFailed);
        assert_eq!(apply_filter(b"LZWDecode", &bytes, None).unwrap(), b"ABABABA");
    }

    #[test]
    fn png_predictor_rows() {
        // 8-bit gray, 3 pixels per row: bpp = 1, row = 3.
        let p = parms(12, 1, 8, 3);
        let data = [
            1, 5, 0, 0, // Sub  -> 5 5 5
            2, 1, 1, 1, // Up   -> 6 6 6
            3, 2, 0, 0, // Avg  -> 5 5 5
            4, 1, 1, 1, // Paeth-> 6 7 8
            0, 9, 9, 9, // None -> 9 9 9
        ];
        let out = png_unpredict(&data, &p).unwrap();
        assert_eq!(out, [5, 5, 5, 6, 6, 6, 5, 5, 5, 6, 7, 8, 9, 9, 9]);
        // 16-bit gray, 2 pixels per row: bpp = 2, row = 4; Sub adds the pixel two bytes back.
        let p16 = parms(15, 1, 16, 2);
        assert_eq!(png_unpredict(&[1, 0, 1, 0, 2], &p16).unwrap(), [0, 1, 0, 3]);
        let packed = miniz_oxide::deflate::compress_to_vec_zlib(&data, 6);
        assert_eq!(apply_filter(b"FlateDecode", &packed, Some(&p)).unwrap(), out);
    }

    #[test]
    fn errors_and_limits() {
        assert_eq!(apply_filter(b"DCTDecode", b"", None).unwrap_err().code, Code::UnsupportedFilter);
        assert_eq!(apply_filter(b"FlateDecode", b"", Some(&parms(2, 1, 8, 1))).unwrap_err().code, Code::UnsupportedFilter);
        assert_eq!(apply_filter(b"FlateDecode", b"", Some(&parms(9, 1, 8, 1))).unwrap_err().code, Code::UnsupportedFilter);
        assert!(!is_supported(b"DCTDecode"));
        assert!(is_supported(b"FlateDecode"));
        assert_eq!(png_unpredict(&[0, 1, 2], &parms(12, 1, 8, 3)).unwrap_err().code, Code::FilterDecodeFailed);
        assert_eq!(png_unpredict(&[9, 1, 2, 3], &parms(12, 1, 8, 3)).unwrap_err().code, Code::FilterDecodeFailed);
        let mut d = crate::object::Dict::new();
        d.insert("/Predictor", Object::Int(15));
        d.insert("/Columns", Object::Int(7));
        let pp = DecodeParms::from_dict(&d);
        assert_eq!((pp.predictor, pp.colors, pp.bits_per_component, pp.columns, pp.early_change), (15, 1, 8, 7, 1));
    }
}
