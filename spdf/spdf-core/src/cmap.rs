//! `/ToUnicode` CMap parsing (spec §5: strings are decoded with the current font's `/ToUnicode`).
//!
//! A ToUnicode CMap maps character codes (1–4 bytes) to UTF-16BE sequences through
//! `codespacerange`, `bfchar` and `bfrange` (PDF 32000-1 §9.10.3). Parsing is strict about the
//! structure it uses and ignores the sections a ToUnicode CMap never carries (`cidrange`,
//! `usecmap`, ...): a wrong mapping can only miss a genuine claim, never forge one.

use crate::bail;
use crate::error::{Code, Error, Result};
use alloc::vec;
use alloc::vec::Vec;

/// Total mappings kept for one CMap.
pub const MAX_MAPPINGS: usize = 1 << 20;
/// Codes are at most four bytes (PDF hex strings up to 4 for CMaps).
pub const MAX_CODE_LEN: usize = 4;
/// One `bfrange` may not expand to more than this many codes.
pub const MAX_RANGE: u32 = 1 << 16;

/// A parsed `/ToUnicode` CMap: codespace ranges plus sorted `(code, len) -> UTF-16` mappings.
#[derive(Debug, Clone, Default)]
pub struct ToUnicode {
    codespace: Vec<(Vec<u8>, Vec<u8>)>,
    /// Sorted by `(len, code value)`.
    map: Vec<(u32, u8, Vec<u16>)>,
}

impl ToUnicode {
    /// Parse the CMap text. Malformed structure → [`Code::ToUnicodeMalformed`].
    pub fn parse(data: &[u8]) -> Result<ToUnicode> {
        let mut p = Parser { data, pos: 0 };
        let mut tu = ToUnicode::default();
        loop {
            p.skip();
            if p.pos >= data.len() {
                break;
            }
            let word = p.word();
            match word.as_slice() {
                b"begincodespacerange" => {
                    loop {
                        p.skip();
                        let k = p.word();
                        match k.as_slice() {
                            b"endcodespacerange" => break,
                            _ => {
                                // The keyword reader consumed a `<hex>` as a word only if it was
                                // not delimited; parse the pair explicitly instead.
                                p.pos -= k.len();
                                let lo = p.hex()?;
                                let hi = p.hex()?;
                                if lo.is_empty() || lo.len() != hi.len() || lo.len() > MAX_CODE_LEN {
                                    bail!(Code::ToUnicodeMalformed, "codespace range with mismatched lengths");
                                }
                                tu.codespace.push((lo, hi));
                                if tu.codespace.len() > (1 << 16) {
                                    bail!(Code::LimitExceeded, "more than 65536 codespace ranges");
                                }
                            }
                        }
                    }
                }
                b"beginbfchar" => {
                    loop {
                        p.skip();
                        if p.looking_at(b"endbfchar") {
                            p.word();
                            break;
                        }
                        let src = p.hex()?;
                        let dst = p.dst()?;
                        if src.is_empty() || src.len() > MAX_CODE_LEN {
                            bail!(Code::ToUnicodeMalformed, "bfchar source with an invalid length");
                        }
                        tu.insert(&src, dst)?;
                    }
                }
                b"beginbfrange" => {
                    loop {
                        p.skip();
                        if p.looking_at(b"endbfrange") {
                            p.word();
                            break;
                        }
                        let lo = p.hex()?;
                        let hi = p.hex()?;
                        if lo.is_empty() || lo.len() != hi.len() || lo.len() > MAX_CODE_LEN {
                            bail!(Code::ToUnicodeMalformed, "bfrange bounds with mismatched lengths");
                        }
                        p.skip();
                        if p.data.get(p.pos) == Some(&b'[') {
                            p.pos += 1;
                            let mut k = 0u32;
                            loop {
                                p.skip();
                                if p.data.get(p.pos) == Some(&b']') {
                                    p.pos += 1;
                                    break;
                                }
                                let code = add_code(&lo, k);
                                let dst = p.dst()?;
                                tu.insert(&code, dst)?;
                                k += 1;
                                if k > MAX_RANGE {
                                    bail!(Code::LimitExceeded, "bfrange array longer than {MAX_RANGE}");
                                }
                            }
                        } else {
                            let base = p.dst()?;
                            let start = code_value(&lo);
                            let end = code_value(&hi);
                            if end < start {
                                bail!(Code::ToUnicodeMalformed, "bfrange with hi < lo");
                            }
                            let count = end - start + 1;
                            if count > MAX_RANGE {
                                bail!(Code::LimitExceeded, "bfrange wider than {MAX_RANGE} codes");
                            }
                            for k in 0..count {
                                let code = add_code(&lo, k);
                                let dst = increment_utf16(&base, k);
                                tu.insert(&code, dst)?;
                            }
                        }
                    }
                }
                b"begincidrange" | b"begincidchar" | b"beginnotdefrange" | b"beginnotdefchar" => {
                    // Not part of a ToUnicode CMap: skip to the matching end keyword.
                    let end = match word.as_slice() {
                        b"begincidrange" => b"endcidrange".as_slice(),
                        b"begincidchar" => b"endcidchar".as_slice(),
                        b"beginnotdefrange" => b"endnotdefrange".as_slice(),
                        _ => b"endnotdefchar".as_slice(),
                    };
                    while p.pos < data.len() && !p.looking_at(end) {
                        p.pos += 1;
                    }
                    p.word();
                }
                _ => {
                    // `usecmap`, `def`, `WMode`, `CIDSystemInfo`, numbers, names: ignored.
                }
            }
        }
        tu.map.sort_unstable_by_key(|(code, len, _)| (*len, *code));
        tu.map.dedup_by(|a, b| a.0 == b.0 && a.1 == b.1);
        Ok(tu)
    }

    fn insert(&mut self, code: &[u8], dst: Vec<u16>) -> Result<()> {
        if code.len() > MAX_CODE_LEN {
            bail!(Code::ToUnicodeMalformed, "code longer than {MAX_CODE_LEN} bytes");
        }
        let len = code.len() as u8;
        let value = code.iter().fold(0u32, |a, &b| (a << 8) | b as u32);
        self.map.push((value, len, dst));
        if self.map.len() > MAX_MAPPINGS {
            bail!(Code::LimitExceeded, "more than {MAX_MAPPINGS} CMap mappings");
        }
        Ok(())
    }

    /// UTF-16BE code units for `code`, if mapped.
    pub fn lookup(&self, code: &[u8]) -> Option<&[u16]> {
        if code.is_empty() || code.len() > MAX_CODE_LEN {
            return None;
        }
        let len = code.len() as u8;
        let value = code.iter().fold(0u32, |a, &b| (a << 8) | b as u32);
        let i = self.map.binary_search_by_key(&(len, value), |(c, l, _)| (*l, *c)).ok()?;
        Some(&self.map[i].2)
    }

    /// `Some(n)` when every codespace range (or, without one, every mapping) has length `n`.
    pub fn code_len(&self) -> Option<usize> {
        let mut len = None;
        for (lo, _) in &self.codespace {
            match len {
                None => len = Some(lo.len()),
                Some(n) if n == lo.len() => {}
                Some(_) => return None,
            }
        }
        if len.is_some() {
            return len;
        }
        for (_, l, _) in &self.map {
            match len {
                None => len = Some(*l as usize),
                Some(n) if n == *l as usize => {}
                Some(_) => return None,
            }
        }
        len
    }

    /// Longest code length in the codespace (0 when there is none).
    pub fn longest_code(&self) -> usize {
        self.codespace.iter().map(|(lo, _)| lo.len()).max().unwrap_or(0)
    }

    pub fn is_empty(&self) -> bool {
        self.map.is_empty()
    }

    /// Number of mappings (tests, diagnostics).
    pub fn len(&self) -> usize {
        self.map.len()
    }
}

fn code_value(code: &[u8]) -> u32 {
    code.iter().fold(0u32, |a, &b| (a << 8) | b as u32)
}

/// `base + k` as a code of the same width (no carry beyond the width).
fn add_code(base: &[u8], k: u32) -> Vec<u8> {
    let mut v = code_value(base) as u64 + k as u64;
    let mask = if base.len() >= 4 { 0xFFFF_FFFFu64 } else { (1u64 << (8 * base.len())) - 1 };
    v &= mask;
    let mut out = vec![0u8; base.len()];
    for i in (0..base.len()).rev() {
        out[i] = (v & 0xFF) as u8;
        v >>= 8;
    }
    out
}

/// `base` with `k` added to the last UTF-16 unit, carrying into earlier units (PDF 9.10.3).
fn increment_utf16(base: &[u16], k: u32) -> Vec<u16> {
    let mut out = base.to_vec();
    if out.is_empty() {
        return out;
    }
    if k == 0 {
        return out;
    }
    let mut carry = k as u64;
    for unit in out.iter_mut().rev() {
        let v = *unit as u64 + carry;
        *unit = (v & 0xFFFF) as u16;
        carry = v >> 16;
        if carry == 0 {
            break;
        }
    }
    out
}

struct Parser<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Parser<'a> {
    fn skip(&mut self) {
        while self.pos < self.data.len() {
            let b = self.data[self.pos];
            if crate::lexer::is_ws(b) {
                self.pos += 1;
            } else if b == b'%' {
                while self.pos < self.data.len() && !crate::lexer::is_eol(self.data[self.pos]) {
                    self.pos += 1;
                }
            } else {
                break;
            }
        }
    }

    fn looking_at(&mut self, kw: &[u8]) -> bool {
        self.skip();
        let end = self.pos + kw.len();
        self.data[self.pos..].starts_with(kw) && (end >= self.data.len() || !crate::lexer::is_regular(self.data[end]))
    }

    /// The next keyword or token up to whitespace (no `<`/`(` handling).
    fn word(&mut self) -> Vec<u8> {
        self.skip();
        let start = self.pos;
        while self.pos < self.data.len() && crate::lexer::is_regular(self.data[self.pos]) {
            self.pos += 1;
        }
        if self.pos == start && self.pos < self.data.len() {
            self.pos += 1; // a single delimiter such as `/`
        }
        self.data[start..self.pos].to_vec()
    }

    /// `<hex>` → bytes (whitespace allowed inside).
    fn hex(&mut self) -> Result<Vec<u8>> {
        self.skip();
        if self.data.get(self.pos) != Some(&b'<') {
            bail!(Code::ToUnicodeMalformed, "expected a hex string at CMap offset {}", self.pos);
        }
        self.pos += 1;
        let mut out = Vec::new();
        let mut nibble = None;
        while self.pos < self.data.len() {
            let b = self.data[self.pos];
            self.pos += 1;
            if b == b'>' {
                if let Some(hi) = nibble {
                    out.push(hi << 4);
                }
                return Ok(out);
            }
            if crate::lexer::is_ws(b) {
                continue;
            }
            let v = match b {
                b'0'..=b'9' => b - b'0',
                b'a'..=b'f' => b - b'a' + 10,
                b'A'..=b'F' => b - b'A' + 10,
                _ => bail!(Code::ToUnicodeMalformed, "invalid hex digit in CMap at offset {}", self.pos - 1),
            };
            if let Some(hi) = nibble.take() {
                out.push(hi << 4 | v);
            } else {
                nibble = Some(v);
            }
            if out.len() > 64 {
                bail!(Code::ToUnicodeMalformed, "CMap string longer than 64 bytes");
            }
        }
        bail!(Code::ToUnicodeMalformed, "unterminated hex string in CMap");
    }

    /// A destination: a `<hex>` string or a `(literal)` string, both as UTF-16BE octets.
    fn dst(&mut self) -> Result<Vec<u16>> {
        self.skip();
        let bytes = match self.data.get(self.pos) {
            Some(b'<') => self.hex()?,
            Some(b'(') => self.literal()?,
            _ => bail!(Code::ToUnicodeMalformed, "expected a destination string at CMap offset {}", self.pos),
        };
        if bytes.len() % 2 != 0 {
            bail!(Code::ToUnicodeMalformed, "destination with an odd number of bytes");
        }
        Ok(bytes.chunks_exact(2).map(|c| (c[0] as u16) << 8 | c[1] as u16).collect())
    }

    fn literal(&mut self) -> Result<Vec<u8>> {
        debug_assert_eq!(self.data.get(self.pos), Some(&b'('));
        self.pos += 1;
        let mut out = Vec::new();
        let mut depth = 1usize;
        while self.pos < self.data.len() {
            let b = self.data[self.pos];
            self.pos += 1;
            match b {
                b'\\' => {
                    if let Some(&e) = self.data.get(self.pos) {
                        self.pos += 1;
                        match e {
                            b'n' => out.push(b'\n'),
                            b'r' => out.push(b'\r'),
                            b't' => out.push(b'\t'),
                            b'0'..=b'7' => {
                                let mut v = (e - b'0') as u32;
                                let mut n = 1;
                                while n < 3 {
                                    match self.data.get(self.pos) {
                                        Some(&c) if (b'0'..=b'7').contains(&c) => {
                                            v = v * 8 + (c - b'0') as u32;
                                            self.pos += 1;
                                            n += 1;
                                        }
                                        _ => break,
                                    }
                                }
                                out.push(v as u8);
                            }
                            other => out.push(other),
                        }
                    }
                }
                b'(' => {
                    depth += 1;
                    out.push(b'(');
                }
                b')' => {
                    depth -= 1;
                    if depth == 0 {
                        return Ok(out);
                    }
                    out.push(b')');
                }
                _ => out.push(b),
            }
        }
        Err(Error::new(Code::ToUnicodeMalformed, "unterminated literal string in CMap"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CMAP: &str = r#"
/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfchar
<0003> <0020>
<0024> <0041>
endbfchar
1 beginbfrange
<0025> <0027> <0042>
endbfrange
1 beginbfrange
<0030> <0032> [<0061> <0062> <0063>]
endbfrange
1 beginbfrange
<0100> <0101> <D800DC00>
endbfrange
endcmap
CMapName currentdict /CMap defineresource pop
end
end
"#;

    #[test]
    fn parses_codespace_bfchar_and_bfrange() {
        let tu = ToUnicode::parse(CMAP.as_bytes()).unwrap();
        assert_eq!(tu.code_len(), Some(2));
        assert_eq!(tu.longest_code(), 2);
        assert_eq!(tu.lookup(&[0x00, 0x03]), Some(&[0x0020u16][..]));
        assert_eq!(tu.lookup(&[0x00, 0x24]), Some(&[0x0041][..]));
        assert_eq!(tu.lookup(&[0x00, 0x25]), Some(&[0x0042][..]));
        assert_eq!(tu.lookup(&[0x00, 0x27]), Some(&[0x0044][..]));
        assert_eq!(tu.lookup(&[0x00, 0x31]), Some(&[0x0062][..]));
        // Non-BMP destination: surrogate pair.
        assert_eq!(tu.lookup(&[0x01, 0x00]), Some(&[0xD800, 0xDC00][..]));
        assert_eq!(tu.lookup(&[0x01, 0x01]), Some(&[0xD800, 0xDC01][..]));
        assert_eq!(tu.lookup(&[0x00, 0x28]), None);
        assert_eq!(tu.len(), 10);
    }

    #[test]
    fn literal_destinations_and_comments() {
        // A literal destination is still UTF-16BE octets: (\000B) is U+0042.
        let cmap = b"1 begincodespacerange <00> <FF> endcodespacerange\n% comment\n\
                     1 beginbfchar\n<41> (\\000B)\nendbfchar\n";
        let tu = ToUnicode::parse(cmap).unwrap();
        assert_eq!(tu.lookup(&[0x41]), Some(&[0x0042][..]));
        assert_eq!(tu.code_len(), Some(1));
    }

    #[test]
    fn errors() {
        let bad: &[&[u8]] = &[
            b"1 beginbfchar <0000> endbfchar",
            b"1 beginbfchar <0000> <00> endbfchar",     // odd destination
            b"1 begincodespacerange <00> <0000> endcodespacerange", // length mismatch
            b"1 beginbfrange <0002> <0001> <0041> endbfrange", // hi < lo
            b"1 beginbfchar <0000> <0041>",
        ];
        for cmap in bad {
            let e = ToUnicode::parse(cmap).unwrap_err();
            assert!(matches!(e.code, Code::ToUnicodeMalformed), "{:?}: {e}", core::str::from_utf8(cmap));
        }
        // A range wider than MAX_RANGE (3-byte codes cover 2^24 values).
        let wide = b"1 beginbfrange <000000> <FFFFFF> <0041> endbfrange";
        assert_eq!(ToUnicode::parse(wide).unwrap_err().code, Code::LimitExceeded);
    }

    #[test]
    fn empty_cmap_is_empty() {
        let tu = ToUnicode::parse(b"/CMapName /X def").unwrap();
        assert!(tu.is_empty());
        assert_eq!(tu.code_len(), None);
        assert_eq!(tu.lookup(&[0]), None);
    }
}
