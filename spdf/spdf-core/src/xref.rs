//! Cross-reference chain of the signed revision `S` (spec §4 X1, X2, X5).
//!
//! Starting from the `startxref` value found by R4, the chain is followed through `/Prev`
//! (and `/XRefStm` for hybrid files) with strict, lazy parsing: classic tables are not decoded
//! up front, each needed entry is read from its 20-byte slot on lookup. Nothing is repaired.

use crate::bail;
use crate::error::{Code, Result};
use crate::filters;
use crate::lexer::{self, Lexer};
use crate::object::{Dict, Object};
use alloc::vec;
use alloc::vec::Vec;

/// X1: the chain has at most 64 sections.
pub const MAX_SECTIONS: usize = 64;

/// One xref entry.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Entry {
    /// type 0 / `f`
    Free { gen: u32 },
    /// type 1: offset of `n g obj` in `S`
    Direct { off: u32, gen: u32 },
    /// type 2: (object stream number, index inside it)
    InObjStm { stm: u32, idx: u32 },
}

impl Entry {
    /// X2 decision for this entry.
    pub fn locator(self) -> Locator {
        match self {
            Entry::Free { .. } => Locator::Unavailable,
            Entry::Direct { off, .. } => Locator::Direct { off },
            Entry::InObjStm { stm, idx } => Locator::InObjStm { stm, idx },
        }
    }
}

/// X2: where the newest section that has an entry for `n` says the object lives. A missing entry
/// and a free entry both read as [`Locator::Unavailable`]; [`Xref::locate`] keeps them apart.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Locator {
    Unavailable,
    Direct { off: u32 },
    InObjStm { stm: u32, idx: u32 },
}

struct ClassicSub {
    start: u32,
    count: u32,
    entries_off: usize,
}

enum Kind {
    Classic { subs: Vec<ClassicSub>, trailer: Dict },
    Stream { index: Vec<(u32, u32)>, entries: Vec<Entry>, trailer: Dict },
}

struct Section {
    kind: Kind,
    prev: Option<u32>,
    /// Reached through a classic trailer's `/XRefStm` (hybrid file).
    via_xref_stm: bool,
}

impl Section {
    fn trailer(&self) -> &Dict {
        match &self.kind {
            Kind::Classic { trailer, .. } => trailer,
            Kind::Stream { trailer, .. } => trailer,
        }
    }

    fn entry(&self, s: &[u8], n: u32) -> Result<Option<Entry>> {
        match &self.kind {
            Kind::Classic { subs, .. } => {
                for sub in subs {
                    if n >= sub.start && n < sub.start + sub.count {
                        return classic_entry(s, sub.entries_off + 20 * (n - sub.start) as usize).map(Some);
                    }
                }
                Ok(None)
            }
            Kind::Stream { index, entries, .. } => {
                let mut base = 0usize;
                for &(first, count) in index {
                    if n >= first && n < first + count {
                        return Ok(Some(entries[base + (n - first) as usize]));
                    }
                    base += count as usize;
                }
                Ok(None)
            }
        }
    }
}

/// Reads the 20-byte entry at `pos`: `nnnnnnnnnn ggggg t` + 2-byte EOL.
fn classic_entry(s: &[u8], pos: usize) -> Result<Entry> {
    let bad = || crate::error::Error::new(Code::XrefSectionMalformed, alloc::format!("bad classic xref entry at offset {pos}"));
    let e = s.get(pos..pos + 20).ok_or_else(bad)?;
    let num = |k: usize, len: usize| -> Result<u32> {
        let mut v: u32 = 0;
        for &c in &e[k..k + len] {
            if !c.is_ascii_digit() {
                return Err(bad());
            }
            v = v
                .checked_mul(10)
                .and_then(|v| v.checked_add((c - b'0') as u32))
                .ok_or_else(|| bad())?;
        }
        Ok(v)
    };
    let off = num(0, 10)?;
    let gen = num(11, 5)?;
    let entry = match e[17] {
        b'n' => Entry::Direct { off, gen },
        b'f' => Entry::Free { gen },
        _ => return Err(bad()),
    };
    if e[10] != b' ' || e[16] != b' ' || lexer::is_regular(e[18]) || lexer::is_regular(e[19]) {
        return Err(bad());
    }
    Ok(entry)
}

/// The cross-reference chain of `S`, newest section first.
pub struct Xref<'a> {
    s: &'a [u8],
    sections: Vec<Section>,
    /// At least one classic trailer carried `/XRefStm` (hybrid-reference file).
    has_hybrid: bool,
}

fn section_malformed(off: usize, why: &str) -> crate::error::Error {
    crate::error::Error::new(Code::XrefSectionMalformed, alloc::format!("xref section at offset {off}: {why}"))
}

impl<'a> Xref<'a> {
    /// X1: build the chain that starts at `startxref` inside `s = S`. `gap` is `[b, c)`: stream
    /// data of an xref stream may not enter it or leave `S` (X6).
    pub fn build(s: &'a [u8], startxref: usize, gap: (usize, usize)) -> Result<Xref<'a>> {
        if startxref >= s.len() {
            bail!(Code::RevisionEndMalformed, "startxref {startxref} is outside the signed revision ({} bytes)", s.len());
        }
        let mut sections = Vec::new();
        let mut has_hybrid = false;
        let mut off = startxref;
        let mut visited: Vec<usize> = Vec::new();
        loop {
            if visited.contains(&off) {
                bail!(Code::XrefPrevNotEarlier, "xref chain revisits offset {off}");
            }
            visited.push(off);
            let mut sec = parse_section(s, off, gap)?;
            if trailer_encrypted(sec.trailer()) {
                bail!(Code::DocumentEncrypted, "trailer at offset {off} has /Encrypt");
            }
            if let Some(x) = sec.xref_stm() {
                // X5: the classic trailer is paired with an xref stream whose entries override
                // the table's (PDF >= 1.5 semantics). It is newer than the table it is named from.
                has_hybrid = true;
                if x as usize >= s.len() || visited.contains(&(x as usize)) {
                    bail!(Code::XrefSectionMalformed, "/XRefStm {x} is outside the signed revision or cycles");
                }
                let mut stm = parse_section(s, x as usize, gap)?;
                if !matches!(stm.kind, Kind::Stream { .. }) {
                    bail!(Code::XrefSectionMalformed, "/XRefStm {x} does not point at an xref stream");
                }
                if trailer_encrypted(stm.trailer()) {
                    bail!(Code::DocumentEncrypted, "xref stream at offset {x} has /Encrypt");
                }
                stm.via_xref_stm = true;
                visited.push(x as usize);
                sections.push(stm);
            }
            let prev = sec.prev.take();
            sections.push(sec);
            match prev {
                None => break,
                Some(p) => {
                    // Ruling Q1: `/Prev` may point forward (linearized files). The chain is valid
                    // if it is acyclic, has at most 64 sections, and every section lies inside S;
                    // `xref_prev_not_earlier` now means only an out-of-S or cyclic target.
                    let p = p as usize;
                    if p >= s.len() {
                        bail!(Code::XrefPrevNotEarlier, "/Prev {p} at xref section {off} lies outside the signed revision ({} bytes)", s.len());
                    }
                    if visited.contains(&p) {
                        bail!(Code::XrefPrevNotEarlier, "/Prev {p} at xref section {off} closes a cycle");
                    }
                    if sections.len() >= MAX_SECTIONS {
                        bail!(Code::XrefTooManySections, "more than {MAX_SECTIONS} xref sections");
                    }
                    off = p;
                }
            }
        }
        Ok(Xref { s, sections, has_hybrid })
    }

    /// The newest section's trailer dictionary (xref stream dictionary for stream sections).
    pub fn trailer(&self) -> &Dict {
        self.sections[0].trailer()
    }

    pub fn has_hybrid(&self) -> bool {
        self.has_hybrid
    }

    /// `/Root` of the final trailer.
    pub fn root(&self) -> Result<(u32, u32)> {
        match self.trailer().get_present("/Root") {
            Some(Object::Ref(n, g)) => Ok((*n, *g)),
            Some(_) => bail!(Code::CatalogMalformed, "/Root of the final trailer is not an indirect reference"),
            None => bail!(Code::CatalogMissing, "the final trailer of the signed revision has no /Root"),
        }
    }

    /// X2 (+X5): the newest entry for object number `n`, or `None` when no section has one.
    pub fn locate(&self, n: u32) -> Result<Option<Entry>> {
        let full = self.locate_in(self.sections.iter(), n)?;
        if self.has_hybrid {
            // X5: an object that a PDF 1.4 reader (classic tables only) would resolve differently
            // from a PDF >= 1.5 reader is a parser differential: reject.
            let classic = self.locate_in(self.sections.iter().filter(|s| !s.via_xref_stm), n)?;
            if classic.map(Entry::locator) != full.map(Entry::locator) {
                bail!(
                    Code::HybridConflict,
                    "object {n} resolves as {:?} without /XRefStm and as {:?} with it",
                    classic.map(Entry::locator),
                    full.map(Entry::locator)
                );
            }
        }
        Ok(full)
    }

    fn locate_in<'i>(&self, sections: impl Iterator<Item = &'i Section>, n: u32) -> Result<Option<Entry>> {
        for sec in sections {
            if let Some(e) = sec.entry(self.s, n)? {
                return Ok(Some(e));
            }
        }
        Ok(None)
    }

    /// Number of sections in the chain.
    pub fn len(&self) -> usize {
        self.sections.len()
    }
}

fn trailer_encrypted(d: &Dict) -> bool {
    d.get_present("/Encrypt").is_some()
}

impl Section {
    fn xref_stm(&self) -> Option<u32> {
        match self.trailer().get_present("/XRefStm") {
            Some(Object::Int(x)) if *x >= 0 => Some(*x as u32),
            _ => None,
        }
    }
}

/// Parse the xref section (classic table or xref stream) that starts at `off`.
fn parse_section(s: &[u8], off: usize, gap: (usize, usize)) -> Result<Section> {
    let mut lx = Lexer::new(s, off);
    if lx.consume_keyword(b"xref") {
        return parse_classic(s, &mut lx, off);
    }
    let raw = lexer::parse_indirect(s, off).map_err(|_| section_malformed(off, "neither `xref` nor an indirect object"))?;
    let (dict, data_start) = match (raw.dict, raw.stream_data_start) {
        (Some(d), Some(p)) => (d, p),
        _ => return Err(section_malformed(off, "the object at startxref is not a stream")),
    };
    if dict.get_name("/Type")? != Some(b"XRef".as_slice()) {
        return Err(section_malformed(off, "the stream at startxref is not /Type /XRef"));
    }
    parse_xref_stream(s, dict, data_start, off, gap)
}

fn parse_classic(s: &[u8], lx: &mut Lexer<'_>, off: usize) -> Result<Section> {
    let mut subs = Vec::new();
    loop {
        if lx.eof() {
            return Err(section_malformed(off, "unterminated classic table"));
        }
        if lx.consume_keyword(b"trailer") {
            break;
        }
        let start = lx.parse_uint().map_err(|_| section_malformed(off, "expected a subsection header"))?;
        let count = lx.parse_uint().map_err(|_| section_malformed(off, "expected a subsection header"))?;
        // Exactly one EOL (CRLF or LF) after the subsection header.
        if s.get(lx.pos) == Some(&b'\r') {
            lx.pos += 1;
        }
        if s.get(lx.pos) == Some(&b'\n') {
            lx.pos += 1;
        }
        let entries_off = lx.pos;
        let end = entries_off as u64 + 20 * count;
        if end > s.len() as u64 {
            return Err(section_malformed(off, "subsection extends past the end of the signed revision"));
        }
        lx.pos = end as usize;
        subs.push(ClassicSub { start: start as u32, count: count as u32, entries_off });
        if subs.len() > 65536 {
            bail!(Code::LimitExceeded, "classic xref table with more than 65536 subsections");
        }
    }
    let trailer = match lx.parse_object() {
        Ok(Object::Dict(d)) => d,
        _ => return Err(section_malformed(off, "no trailer dictionary after the classic table")),
    };
    let prev = match trailer.get_present("/Prev") {
        None => None,
        Some(Object::Int(p)) if *p >= 0 => Some(*p as u32),
        Some(_) => return Err(section_malformed(off, "/Prev is not a non-negative integer")),
    };
    Ok(Section { kind: Kind::Classic { subs, trailer }, prev, via_xref_stm: false })
}

fn parse_xref_stream(s: &[u8], dict: Dict, data_start: usize, off: usize, gap: (usize, usize)) -> Result<Section> {
    let length = match dict.get_present("/Length") {
        Some(Object::Int(l)) if *l >= 0 => *l as usize,
        _ => return Err(section_malformed(off, "the xref stream has no direct /Length")),
    };
    let data_end = data_start as u64 + length as u64;
    if data_end > s.len() as u64 {
        bail!(Code::StreamOutsideRevision, "xref stream at offset {off} crosses the end of the signed revision");
    }
    if data_start < gap.1 && data_end > gap.0 as u64 {
        bail!(Code::StreamOutsideRevision, "xref stream at offset {off} enters the signature gap");
    }
    let data_end = data_end as usize;
    let raw = &s[data_start..data_end];
    let decoded = match dict.get_present("/Filter") {
        None => raw.to_vec(),
        Some(_) => {
            let filters_list = filters_for(&dict)?;
            let mut cur = raw.to_vec();
            for (name, parms) in &filters_list {
                cur = filters::apply_filter(name, &cur, parms.as_ref())?;
            }
            cur
        }
    };
    let w: Vec<usize> = match dict.get_array("/W")? {
        Some(arr) if !arr.is_empty() && arr.len() <= 3 => {
            arr.iter()
                .map(|o| match o {
                    Object::Int(w) if (0..=8).contains(w) => Ok(*w as usize),
                    _ => Err(section_malformed(off, "/W has an invalid field width")),
                })
                .collect::<Result<_>>()?
        }
        _ => return Err(section_malformed(off, "/W is missing or malformed")),
    };
    let row_len: usize = w.iter().sum();
    if row_len == 0 {
        return Err(section_malformed(off, "/W sums to zero"));
    }
    let size = match dict.get_present("/Size") {
        Some(Object::Int(n)) if *n > 0 => *n as u32,
        _ => return Err(section_malformed(off, "/Size is missing or not a positive integer")),
    };
    let mut index: Vec<(u32, u32)> = Vec::new();
    match dict.get_array("/Index")? {
        None => index.push((0, size)),
        Some(arr) => {
            if arr.is_empty() || arr.len() % 2 != 0 {
                return Err(section_malformed(off, "/Index must have an even number of entries"));
            }
            for pair in arr.chunks(2) {
                match (&pair[0], &pair[1]) {
                    (Object::Int(f), Object::Int(c)) if *f >= 0 && *c >= 0 => index.push((*f as u32, *c as u32)),
                    _ => return Err(section_malformed(off, "/Index has invalid entries")),
                }
            }
        }
    }
    let rows: u64 = index.iter().map(|&(_, c)| c as u64).sum();
    if rows.checked_mul(row_len as u64) != Some(decoded.len() as u64) {
        return Err(section_malformed(off, "decoded xref stream length does not match /Index x /W"));
    }
    let field = |row: &[u8], i: usize| -> Result<u64> {
        let wi = w.get(i).copied().unwrap_or(0);
        let start: usize = w[..i.min(w.len())].iter().sum();
        let mut v: u64 = 0;
        for &b in &row[start..start + wi] {
            v = (v << 8) | b as u64;
        }
        if wi > 4 && v > u32::MAX as u64 {
            return Err(section_malformed(off, "xref stream field does not fit in 32 bits"));
        }
        Ok(v)
    };
    let mut entries = Vec::with_capacity(rows as usize);
    for row in decoded.chunks(row_len) {
        let ty = if w[0] == 0 { 1u8 } else { field(row, 0)? as u8 };
        let f1 = field(row, 1)? as u32;
        let f2 = field(row, 2)? as u32;
        entries.push(match ty {
            0 => Entry::Free { gen: f2 },
            1 => Entry::Direct { off: f1, gen: f2 },
            2 => Entry::InObjStm { stm: f1, idx: f2 },
            _ => return Err(section_malformed(off, "xref stream entry has an unknown type")),
        });
    }
    let prev = match dict.get_present("/Prev") {
        None => None,
        Some(Object::Int(p)) if *p >= 0 => Some(*p as u32),
        Some(_) => return Err(section_malformed(off, "/Prev is not a non-negative integer")),
    };
    Ok(Section { kind: Kind::Stream { index, entries, trailer: dict }, prev, via_xref_stm: false })
}

/// `(filter name, decode parms)` pairs of a stream dictionary (X3: filters are applied as declared).
pub(crate) fn filters_for(dict: &Dict) -> Result<Vec<(Vec<u8>, Option<filters::DecodeParms>)>> {
    let names: Vec<Vec<u8>> = match dict.get_present("/Filter") {
        None => return Ok(Vec::new()),
        Some(Object::Name(n)) => vec![n.clone()],
        Some(Object::Array(a)) => {
            let mut v = Vec::new();
            for o in a {
                match o {
                    Object::Name(n) => v.push(n.clone()),
                    _ => bail!(Code::ObjectMalformed, "/Filter array entry is not a name"),
                }
            }
            v
        }
        Some(_) => bail!(Code::ObjectMalformed, "/Filter is neither a name nor an array"),
    };
    let parms: Vec<Option<Dict>> = match dict.get_present("/DecodeParms").or_else(|| dict.get_present("/DP")) {
        None => Vec::new(),
        Some(Object::Dict(d)) => vec![Some(d.clone())],
        Some(Object::Array(a)) => {
            let mut v = Vec::new();
            for o in a {
                match o {
                    Object::Dict(d) => v.push(Some(d.clone())),
                    Object::Null => v.push(None),
                    _ => bail!(Code::ObjectMalformed, "/DecodeParms array entry is neither a dictionary nor null"),
                }
            }
            v
        }
        Some(Object::Null) => Vec::new(),
        Some(_) => bail!(Code::ObjectMalformed, "/DecodeParms is neither a dictionary nor an array"),
    };
    let mut out = Vec::with_capacity(names.len());
    for (i, name) in names.iter().enumerate() {
        let p = parms.get(i).and_then(|d| d.as_ref()).map(filters::DecodeParms::from_dict);
        out.push((name.clone(), p));
    }
    Ok(out)
}

/// Sanity check that the final `endstream`/`endobj` keywords follow a stream's data (X3).
pub(crate) fn expect_stream_end(s: &[u8], mut pos: usize) -> Result<usize> {
    // Optional whitespace (producers disagree on whether the EOL belongs to /Length).
    while s.get(pos).is_some_and(|b| lexer::is_ws(*b)) {
        pos += 1;
    }
    let mut lx = Lexer::new(s, pos);
    lx.expect_keyword(b"endstream").map_err(|_| {
        crate::error::Error::new(Code::ObjectMalformed, alloc::format!("no `endstream` after the declared stream length at offset {pos}"))
    })?;
    lx.skip_ws();
    lx.expect_keyword(b"endobj").map_err(|_| {
        crate::error::Error::new(Code::ObjectMalformed, alloc::format!("no `endobj` after the stream ending at offset {}", lx.pos))
    })?;
    Ok(lx.pos)
}
