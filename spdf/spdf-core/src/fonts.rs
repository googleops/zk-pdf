//! Fonts used on the claimed page: Unicode mapping (spec §5) and advance widths.
//!
//! Simple fonts (Type1/TrueType/Type3): `/ToUnicode` if present, otherwise `/Encoding`
//! (a base encoding of Standard/WinAnsi/MacRoman/PDFDoc plus `/Differences`, mapped to Unicode
//! through the Adobe Glyph List subset). Type0: `/ToUnicode` (bfchar/bfrange, codespace ranges)
//! or a UCS-2 identity CMap; `Identity-H/V` without `/ToUnicode` leaves the font unmappable
//! (shown text then rejects with `unmappable_text`). Font programs are not parsed.

use crate::agl;
use crate::cmap::ToUnicode;
use crate::encoding;
use crate::error::{Code, Error, Result};
use crate::object::{Dict, Object};
use crate::resolver::Reader;
use crate::std14;
use crate::bail;
use alloc::string::{String, ToString};
use alloc::vec;
use alloc::vec::Vec;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FontKind {
    Type1,
    TrueType,
    Type3,
    Type0,
}

/// Advance widths, in 1/1000 em.
enum Widths {
    Simple {
        first: i64,
        /// `/Widths[i]` is the width of code `first + i`; `None` for absent/null entries.
        widths: Vec<Option<f64>>,
        default: f64,
    },
    Cid {
        default: f64,
        /// Sorted, disjoint `(first_cid, last_cid, width)` ranges from `/W`.
        ranges: Vec<(u32, u32, f64)>,
    },
}

pub struct Font {
    pub kind: FontKind,
    /// Bytes per character code (0 = undetermined: the font is unmappable).
    pub code_len: usize,
    /// `/BaseFont` with any subset prefix, for the standard-14 width tables.
    base_font: Vec<u8>,
    /// Simple fonts: code -> Unicode text through `/Encoding` (base + `/Differences`) and the AGL.
    simple: Vec<Option<String>>,
    /// Simple fonts: code -> glyph name of the effective encoding.
    glyph_names: Vec<Option<Vec<u8>>>,
    pub to_unicode: Option<ToUnicode>,
    /// Type0: the CID is a BMP code point (UCS-2 identity CMaps such as `UniGB-UCS2-H`).
    ucs2: bool,
    widths: Widths,
    /// Any text shown with this font rejects with `unmappable_text`.
    pub unmappable: bool,
    /// `/Widths` was absent and the font is not one of the standard 14 (advances are a guess).
    pub widths_are_default: bool,
}

impl Font {
    pub fn load(reader: &mut Reader<'_>, font: Object) -> Result<Font> {
        let dict = match font.as_dict() {
            Some(d) => d.clone(),
            None => bail!(Code::FontMalformed, "the font resource is a {}", font.type_name()),
        };
        let kind = match dict.get_name("/Subtype")? {
            Some(b"Type1") | Some(b"MMType1") => FontKind::Type1,
            Some(b"TrueType") => FontKind::TrueType,
            Some(b"Type3") => FontKind::Type3,
            Some(b"Type0") => FontKind::Type0,
            Some(t) => bail!(Code::FontUnsupported, "font /Subtype /{}", String::from_utf8_lossy(t)),
            None => bail!(Code::FontMalformed, "the font has no /Subtype"),
        };
        let base_font = dict.get_name("/BaseFont")?.map(|b| strip_subset_prefix(b).to_vec()).unwrap_or_default();
        let to_unicode = match dict.get_present("/ToUnicode") {
            Some(v) => {
                let obj = reader.resolve(v)?;
                match &obj {
                    Object::Stream(st) => {
                        let data = reader.stream_bytes(st)?;
                        Some(ToUnicode::parse(&data)?)
                    }
                    _ => bail!(Code::ToUnicodeMalformed, "/ToUnicode is not a stream"),
                }
            }
            None => None,
        };
        if kind == FontKind::Type0 {
            return load_type0(reader, dict, base_font, to_unicode);
        }
        load_simple(reader, dict, kind, base_font, to_unicode)
    }

    /// Split a string into character codes (a trailing partial code is dropped).
    pub fn codes(&self, bytes: &[u8]) -> Vec<u32> {
        let n = self.code_len;
        if n == 0 || n > 4 {
            return Vec::new();
        }
        bytes.chunks_exact(n).map(|c| c.iter().fold(0u32, |a, &b| (a << 8) | b as u32)).collect()
    }

    /// Decode every code of `bytes`: `(code, Unicode text)`.
    pub fn decode_all(&self, bytes: &[u8]) -> Vec<(u32, String)> {
        let codes = self.codes(bytes);
        let mut out = Vec::with_capacity(codes.len());
        let mut i = 0;
        while i < codes.len() {
            let code = codes[i];
            let text = self.decode(code, &bytes[i * self.code_len..(i + 1) * self.code_len]);
            // UCS-2 identity CMaps carry non-BMP characters as surrogate pairs.
            if self.ucs2 && (0xD800..0xDC00).contains(&code) {
                if let Some(&lo) = codes.get(i + 1) {
                    if (0xDC00..0xE000).contains(&lo) {
                        let c = 0x10000 + ((code - 0xD800) << 10) + (lo - 0xDC00);
                        out.push((code, char::from_u32(c).map(|c| c.to_string()).unwrap_or_default()));
                        out.push((lo, String::new()));
                        i += 2;
                        continue;
                    }
                }
            }
            out.push((code, text));
            i += 1;
        }
        out
    }

    fn decode(&self, code: u32, raw: &[u8]) -> String {
        if let Some(tu) = &self.to_unicode {
            if let Some(u) = tu.lookup(raw) {
                return utf16_to_string(u);
            }
        }
        if let Some(Some(s)) = self.simple.get(code as usize) {
            return s.clone();
        }
        if self.ucs2 {
            return char::from_u32(code).map(|c| c.to_string()).unwrap_or_default();
        }
        // No mapping for this code: U+FFFD can never satisfy a claim.
        "\u{FFFD}".to_string()
    }

    /// Advance width of `code` in 1/1000 em.
    pub fn width(&self, code: u32) -> f64 {
        match &self.widths {
            Widths::Simple { first, widths, default } => {
                if let Ok(idx) = usize::try_from(code as i64 - first) {
                    if let Some(Some(w)) = widths.get(idx) {
                        return *w;
                    }
                }
                if let Some(Some(g)) = self.glyph_names.get(code as usize) {
                    if let Ok(g) = core::str::from_utf8(g) {
                        if let Some(w) = std14::std14_width(&self.base_font, g) {
                            return w as f64;
                        }
                    }
                }
                *default
            }
            Widths::Cid { default, ranges } => {
                let i = ranges.partition_point(|r| r.1 < code);
                match ranges.get(i) {
                    Some(r) if r.0 <= code => r.2,
                    _ => *default,
                }
            }
        }
    }

    /// Whether `code` is the single-byte space that word spacing applies to.
    pub fn is_space(&self, code: u32) -> bool {
        self.code_len == 1 && code == 32
    }
}

/// `ABCDEF+Times-Roman` -> `Times-Roman` (subset prefix = 6 uppercase letters plus `+`).
fn strip_subset_prefix(name: &[u8]) -> &[u8] {
    if name.len() > 7 && name[6] == b'+' && name[..6].iter().all(|b| b.is_ascii_uppercase()) {
        &name[7..]
    } else {
        name
    }
}


/// Fill `glyph_names`/`simple` from a base-encoding table (code -> glyph name -> AGL Unicode).
fn apply_base(table: &[Option<&'static str>; 256], glyph_names: &mut [Option<Vec<u8>>], simple: &mut [Option<String>]) {
    for c in 0..256 {
        if let Some(g) = table[c] {
            glyph_names[c] = Some(g.as_bytes().to_vec());
            simple[c] = Some(agl::glyph_to_text(g.as_bytes()));
        }
    }
}
fn load_simple(reader: &mut Reader<'_>, dict: Dict, kind: FontKind, base_font: Vec<u8>, to_unicode: Option<ToUnicode>) -> Result<Font> {
    let mut simple: Vec<Option<String>> = vec![None; 256];
    let mut glyph_names: Vec<Option<Vec<u8>>> = vec![None; 256];
    let enc = match dict.get_present("/Encoding") {
        Some(v) => Some(reader.resolve(v)?),
        None => None,
    };
    match enc {
        None => {
            if kind != FontKind::Type3 {
                // Ruling Q16: non-symbolic simple fonts without /ToUnicode or /Encoding default
                // to WinAnsiEncoding (what most real producers emit); the symbolic standard faces
                // keep their conventional tables. A wrong default can only miss a genuine claim.
                let name: &[u8] = if strip_subset_prefix(&base_font) == b"Symbol" {
                    b"SymbolEncoding"
                } else if strip_subset_prefix(&base_font) == b"ZapfDingbats" {
                    b"ZapfDingbatsEncoding"
                } else {
                    b"WinAnsiEncoding"
                };
                if let Some(table) = encoding::base_encoding(name) {
                    apply_base(table, &mut glyph_names, &mut simple);
                }
            }
        }
        Some(Object::Name(n)) => {
            if let Some(table) = encoding::base_encoding(n.as_slice()) {
                apply_base(table, &mut glyph_names, &mut simple);
            } else if n == b"PDFDocEncoding" {
                for c in 0..256 {
                    if let Some(ch) = encoding::pdf_doc_unicode(c as u8) {
                        simple[c] = Some(ch.to_string());
                    }
                }
            } else {
                bail!(Code::FontUnsupported, "unknown /Encoding /{}", String::from_utf8_lossy(&n));
            }
        }
        Some(Object::Dict(d)) => {
            let base_name: &[u8] = d.get_name("/BaseEncoding")?.unwrap_or(b"StandardEncoding");
            if let Some(table) = encoding::base_encoding(base_name) {
                apply_base(table, &mut glyph_names, &mut simple);
            } else if base_name == b"PDFDocEncoding" {
                for c in 0..256 {
                    if let Some(ch) = encoding::pdf_doc_unicode(c as u8) {
                        simple[c] = Some(ch.to_string());
                    }
                }
            } else {
                bail!(Code::FontUnsupported, "unknown /BaseEncoding /{}", String::from_utf8_lossy(base_name));
            }
            if let Some(diffs) = d.get_array("/Differences")? {
                let mut code: i64 = 0;
                for entry in diffs {
                    match entry {
                        Object::Int(c) => code = *c,
                        Object::Name(g) => {
                            if (0..256).contains(&code) {
                                glyph_names[code as usize] = Some(g.clone());
                                simple[code as usize] = Some(agl::glyph_to_text(g));
                                code += 1;
                            } else {
                                bail!(Code::FontMalformed, "/Differences code {code} is out of range");
                            }
                        }
                        _ => bail!(Code::FontMalformed, "/Differences has an entry that is neither an integer nor a name"),
                    }
                }
            }
        }
        Some(_) => bail!(Code::FontMalformed, "/Encoding of a simple font is neither a name nor a dictionary"),
    }
    let first = dict.get_int("/FirstChar")?.unwrap_or(0);
    let last = dict.get_int("/LastChar")?.unwrap_or(255);
    if !(0..=256).contains(&first) || first > last || last > 256 {
        bail!(Code::FontMalformed, "/FirstChar {first} /LastChar {last} out of range");
    }
    let mut widths: Vec<Option<f64>> = vec![None; (last - first + 1) as usize];
    let widths_obj = match dict.get_present("/Widths") {
        Some(v) => Some(reader.resolve(v)?),
        None => None,
    };
    let widths_are_default = match widths_obj.as_ref().and_then(|o| o.as_array()) {
        Some(arr) => {
            if arr.len() != (last - first + 1) as usize {
                bail!(Code::FontMalformed, "/Widths has {} entries, expected {}", arr.len(), last - first + 1);
            }
            for (i, w) in arr.iter().enumerate() {
                match w.as_f64() {
                    Some(w) if w.is_finite() && w >= 0.0 => widths[i] = Some(w),
                    _ => bail!(Code::FontMalformed, "/Widths entry {i} is not a non-negative number"),
                }
            }
            false
        }
        None => true,
    };
    let default = match dict.get_present("/FontDescriptor") {
        Some(fd) => {
            let fd = reader.resolve(fd)?;
            fd.as_dict().and_then(|d| d.get_present("/MissingWidth")).and_then(|w| w.as_f64())
        }
        None => None,
    };
    let default = match default {
        Some(w) if w.is_finite() => w,
        _ => 500.0,
    };
    let widths_are_default = widths_are_default && !std14::is_standard14(&base_font);
    Ok(Font {
        kind,
        code_len: 1,
        base_font,
        simple,
        glyph_names,
        to_unicode,
        ucs2: false,
        widths: Widths::Simple { first, widths, default },
        unmappable: false,
        widths_are_default,
    })
}

fn load_type0(reader: &mut Reader<'_>, dict: Dict, base_font: Vec<u8>, to_unicode: Option<ToUnicode>) -> Result<Font> {
    let (identity, ucs2, code_len) = match dict.get_present("/Encoding") {
        Some(Object::Name(n)) => {
            if n == b"Identity-H" || n == b"Identity-V" {
                (true, false, 2)
            } else if n.windows(4).any(|w| w == b"UCS2") {
                (false, true, 2)
            } else {
                // A predefined CID CMap (Shift-JIS, GBK, ...): codes are decoded through
                // /ToUnicode alone, which must have a uniform code length.
                let n = to_unicode.as_ref().and_then(|t| t.code_len()).unwrap_or(0);
                (false, false, n)
            }
        }
        Some(Object::Stream(_)) | Some(Object::Ref(..)) => {
            // An embedded CMap: as above, /ToUnicode decides the code length.
            let n = to_unicode.as_ref().and_then(|t| t.code_len()).unwrap_or(0);
            (false, false, n)
        }
        _ => bail!(Code::FontMalformed, "Type0 font has no /Encoding"),
    };
    let descendants_obj = match dict.get_present("/DescendantFonts") {
        Some(v) => Some(reader.resolve(v)?),
        None => None,
    };
    let descendants = descendants_obj
        .as_ref()
        .and_then(|o| o.as_array())
        .ok_or_else(|| Error::new(Code::FontMalformed, "Type0 font has no /DescendantFonts array"))?;
    let cid = descendants
        .first()
        .ok_or_else(|| Error::new(Code::FontMalformed, "Type0 font has an empty /DescendantFonts"))?;
    let cid = reader.resolve(cid)?;
    let cid = cid
        .as_dict()
        .ok_or_else(|| Error::new(Code::FontMalformed, "the descendant font is not a dictionary"))?
        .clone();
    let default = cid.get_present("/DW").and_then(|w| w.as_f64()).filter(|w| w.is_finite() && *w >= 0.0).unwrap_or(1000.0);
    let mut ranges: Vec<(u32, u32, f64)> = Vec::new();
    let w_obj = match cid.get_present("/W") {
        Some(v) => Some(reader.resolve(v)?),
        None => None,
    };
    if let Some(w) = w_obj.as_ref().and_then(|o| o.as_array()) {
        // `/W` may contain indirect references (e.g. `[0 110 0 R]`, an array of widths).
        let mut items: Vec<Object> = Vec::with_capacity(w.len());
        for x in w {
            items.push(reader.resolve(x)?);
        }
        let w = items.as_slice();
        let mut i = 0;
        while i < w.len() {
            let c0 = match &w[i] {
                Object::Int(c) if *c >= 0 => *c as u32,
                _ => bail!(Code::FontMalformed, "/W has a malformed entry"),
            };
            match w.get(i + 1) {
                Some(Object::Int(c1)) if *c1 >= 0 => {
                    let width = w.get(i + 2).and_then(|x| x.as_f64()).filter(|x| x.is_finite() && *x >= 0.0);
                    match width {
                        Some(width) => {
                            ranges.push((c0, *c1 as u32, width));
                            i += 3;
                        }
                        None => bail!(Code::FontMalformed, "/W range has a non-numeric width"),
                    }
                }
                Some(Object::Array(ws)) => {
                    for (k, x) in ws.iter().enumerate() {
                        let width = x.as_f64().filter(|x| x.is_finite() && *x >= 0.0);
                        match width {
                            Some(width) => ranges.push((c0 + k as u32, c0 + k as u32, width)),
                            None => bail!(Code::FontMalformed, "/W array has a non-numeric width"),
                        }
                    }
                    i += 2;
                }
                _ => bail!(Code::FontMalformed, "/W has a malformed entry"),
            }
            if ranges.len() > (1 << 16) {
                bail!(Code::LimitExceeded, "more than 65536 /W ranges");
            }
        }
    }
    ranges.sort_by_key(|r| (r.0, r.1));
    let unmappable = code_len == 0 || (identity && to_unicode.is_none());
    let widths_are_default = ranges.is_empty();
    Ok(Font {
        kind: FontKind::Type0,
        code_len,
        base_font,
        simple: Vec::new(),
        glyph_names: Vec::new(),
        to_unicode,
        ucs2,
        widths: Widths::Cid { default, ranges },
        unmappable,
        widths_are_default,
    })
}

/// UTF-16BE code units -> UTF-8 (surrogate pairs joined, lone surrogates -> U+FFFD).
pub fn utf16_to_string(u: &[u16]) -> String {
    let mut s = String::with_capacity(u.len());
    let mut i = 0;
    while i < u.len() {
        let c = u[i];
        if (0xD800..0xDC00).contains(&c) {
            match u.get(i + 1) {
                Some(&lo) if (0xDC00..0xE000).contains(&lo) => {
                    let c = 0x10000u32 + (((c as u32) - 0xD800) << 10) + ((lo as u32) - 0xDC00);
                    s.push(char::from_u32(c).unwrap_or('\u{FFFD}'));
                    i += 2;
                    continue;
                }
                _ => s.push('\u{FFFD}'),
            }
        } else if (0xDC00..0xE000).contains(&c) {
            s.push('\u{FFFD}');
        } else {
            s.push(char::from_u32(c as u32).unwrap_or('\u{FFFD}'));
        }
        i += 1;
    }
    s
}
