//! Object resolution over `S` through its xref chain (spec §4 X2, X3, X4, X6).
//!
//! `Reader` is the only way the relation reaches an object: `get(n, g)` asks the xref chain
//! where `n` lives (newest section first), loads it at exactly that offset, checks the
//! `n g obj` header there, applies the declared filters, and never reads a byte at or after
//! `E = |S|` or inside the signature gap `[b, c)`.

use crate::bail;
use crate::error::{Code, Error, Result};
use crate::filters;
use crate::lexer::{self, Lexer};
use crate::object::{Dict, Object, Stream};
use crate::xref::{self, Entry, Xref};
use alloc::collections::BTreeMap;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;

/// Depth limit for indirect `/Length` chains (spec: depth <= 4).
pub const MAX_LENGTH_DEPTH: u32 = 4;
/// Depth limit for reference chains followed by [`Reader::resolve`].
pub const MAX_REF_DEPTH: u32 = 8;
/// Upper bound on any decoded stream.
pub const MAX_STREAM_LEN: usize = filters::MAX_DECODED_LEN;

struct ObjectStream {
    objnums: Vec<u32>,
    offsets: Vec<usize>,
    first: usize,
}

pub struct Reader<'a> {
    /// `S = F[0:E]`
    pub s: &'a [u8],
    /// The signature gap `[b, c)` inside `S`.
    pub gap: (usize, usize),
    pub xref: Xref<'a>,
    /// Loaded objects by number: (generation at the object header, object).
    objects: BTreeMap<u32, (u32, Object)>,
    /// Decoded stream data by object number.
    decoded: BTreeMap<u32, Vec<u8>>,
    objstms: BTreeMap<u32, ObjectStream>,
}

impl<'a> Reader<'a> {
    pub fn new(s: &'a [u8], gap: (usize, usize), xref: Xref<'a>) -> Self {
        Reader { s, gap, xref, objects: BTreeMap::new(), decoded: BTreeMap::new(), objstms: BTreeMap::new() }
    }

    /// X2-X4: load object `n g` and check it where the xref says it is.
    pub fn get(&mut self, n: u32, g: u32) -> Result<Object> {
        if let Some((gen, obj)) = self.objects.get(&n) {
            if *gen != g {
                bail!(Code::ObjectHeaderMismatch, "object {n} is generation {gen}, referenced as {n} {g} R");
            }
            return Ok(obj.clone());
        }
        match self.xref.locate(n)? {
            None => bail!(Code::ObjectMissing, "no xref section of the signed revision lists object {n}"),
            Some(Entry::Free { .. }) => bail!(Code::ObjectFree, "the newest xref entry for object {n} is free"),
            Some(Entry::Direct { off, .. }) => self.load_direct(n, g, off as usize),
            Some(Entry::InObjStm { stm, idx }) => self.load_from_objstm(n, g, stm, idx),
        }
    }

    /// Follow a reference chain (`n g R` -> object -> ...), depth <= [`MAX_REF_DEPTH`].
    pub fn resolve(&mut self, obj: &Object) -> Result<Object> {
        let mut cur = obj.clone();
        for _ in 0..MAX_REF_DEPTH {
            match cur {
                Object::Ref(n, g) => cur = self.get(n, g)?,
                other => return Ok(other),
            }
        }
        bail!(Code::DepthExceeded, "reference chain deeper than {MAX_REF_DEPTH}");
    }

    /// `resolve` for a reference known as `(n, g)`.
    pub fn get_ref(&mut self, r: (u32, u32)) -> Result<Object> {
        self.get(r.0, r.1)
    }

    /// X3: `n g obj` must sit exactly at `off`, inside `S`, outside the gap.
    fn load_direct(&mut self, n: u32, g: u32, off: usize) -> Result<Object> {
        if off >= self.s.len() {
            bail!(Code::ObjectOutsideRevision, "object {n} is at offset {off}, outside the signed revision ({} bytes)", self.s.len());
        }
        if off >= self.gap.0 && off < self.gap.1 {
            bail!(Code::ObjectOutsideRevision, "object {n} is at offset {off}, inside the signature gap");
        }
        let header_err = |e: Error| Error::new(Code::ObjectHeaderMismatch, format!("object {n} at offset {off}: {}", e.detail));
        let raw = lexer::parse_indirect(self.s, off).map_err(header_err)?;
        if raw.num != n || raw.gen != g {
            bail!(
                Code::ObjectHeaderMismatch,
                "the xref locates object {n} {g} at offset {off}, which holds `{} {} obj`",
                raw.num,
                raw.gen
            );
        }
        if let (Some(dict), Some(data_start)) = (raw.dict, raw.stream_data_start) {
            let length = self.stream_length(&dict, n)?;
            let data_end = data_start as u64 + length as u64;
            if data_end > self.s.len() as u64 {
                bail!(Code::StreamOutsideRevision, "stream data of object {n} crosses the end of the signed revision");
            }
            let data_end = data_end as usize;
            if data_start < self.gap.1 && data_end > self.gap.0 {
                bail!(Code::StreamOutsideRevision, "stream data of object {n} enters the signature gap");
            }
            xref::expect_stream_end(self.s, data_end)?;
            let obj = Object::Stream(Stream { dict, obj_num: n, obj_gen: g, data_start, data_len: length });
            self.objects.insert(n, (g, obj.clone()));
            return Ok(obj);
        }
        let body = raw.body.unwrap_or(Object::Null);
        let mut lx = Lexer::new(self.s, raw.body_end);
        lx.skip_ws();
        lx.expect_keyword(b"endobj")
            .map_err(|_| Error::new(Code::ObjectMalformed, format!("object {n} at offset {off} has no `endobj`")))?;
        self.objects.insert(n, (g, body.clone()));
        Ok(body)
    }

    /// `/Length` of a stream dictionary: direct, or indirect with depth <= [`MAX_LENGTH_DEPTH`].
    fn stream_length(&mut self, dict: &Dict, n: u32) -> Result<usize> {
        match dict.get_present("/Length") {
            Some(v) => self.resolve_length(v.clone(), 0, n),
            None => bail!(Code::ObjectMalformed, "stream {n} has no /Length"),
        }
    }

    fn resolve_length(&mut self, value: Object, depth: u32, n: u32) -> Result<usize> {
        if depth > MAX_LENGTH_DEPTH {
            bail!(Code::DepthExceeded, "indirect /Length chain of stream {n} deeper than {MAX_LENGTH_DEPTH}");
        }
        match value {
            Object::Int(l) if l >= 0 => Ok(l as usize),
            Object::Ref(ln, lg) => {
                let next = self.get(ln, lg)?;
                self.resolve_length(next, depth + 1, n)
            }
            _ => bail!(Code::ObjectMalformed, "/Length of stream {n} is not a non-negative integer"),
        }
    }

    /// X4: object `n` stored at index `idx` of object stream `stm`.
    fn load_from_objstm(&mut self, n: u32, g: u32, stm: u32, idx: u32) -> Result<Object> {
        if g != 0 {
            bail!(Code::ObjectHeaderMismatch, "object {n} in object stream {stm} is generation 0, referenced as {n} {g} R");
        }
        match self.xref.locate(stm)? {
            Some(Entry::InObjStm { .. }) => bail!(Code::ObjectStreamNested, "object stream {stm} is itself stored in an object stream"),
            Some(Entry::Direct { .. }) => {}
            Some(Entry::Free { .. }) => bail!(Code::ObjectStreamNested, "object stream {stm} is free"),
            None => bail!(Code::ObjectMissing, "object stream {stm} is not in the signed revision's xref"),
        }
        let stm_obj = self.get(stm, 0)?;
        let stream = match &stm_obj {
            Object::Stream(stream) => stream,
            _ => bail!(Code::ObjectStreamMalformed, "object {stm} is not a stream"),
        };
        if !self.objstms.contains_key(&stm) {
            let data = self.stream_bytes(stream)?;
            let header = parse_objstm_header(stream, &data)?;
            self.objstms.insert(stm, header);
        }
        let header = &self.objstms[&stm];
        let n_stored = *header.objnums.get(idx as usize).ok_or_else(|| {
            Error::new(Code::ObjectStreamMalformed, format!("index {idx} is beyond object stream {stm}'s /N"))
        })?;
        if n_stored != n {
            bail!(Code::ObjectStreamMalformed, "object stream {stm} index {idx} holds object {n_stored}, not {n}");
        }
        let data_len = self.decoded[&stm].len();
        let start = header.first + header.offsets[idx as usize];
        let end = header.offsets.get(idx as usize + 1).map(|o| header.first + o).unwrap_or(data_len);
        let data = self.decoded[&stm].clone();
        if start > end || end > data.len() {
            bail!(Code::ObjectStreamMalformed, "object {n} in object stream {stm} has an invalid extent");
        }
        let mut lx = Lexer::new(&data, start);
        let body = lx
            .parse_object()
            .map_err(|e| Error::new(Code::ObjectMalformed, format!("object {n} in object stream {stm}: {}", e.detail)))?;
        if matches!(body, Object::Stream(_)) {
            bail!(Code::ObjectStreamNested, "object {n} inside object stream {stm} is a stream");
        }
        lx.skip_ws();
        if lx.pos != end {
            bail!(Code::ObjectStreamMalformed, "trailing bytes after object {n} inside object stream {stm}");
        }
        self.objects.insert(n, (0, body.clone()));
        Ok(body)
    }

    /// Decoded stream bytes (raw data first, then the declared filters). Cached per object.
    pub fn stream_bytes(&mut self, stream: &Stream) -> Result<Vec<u8>> {
        if let Some(d) = self.decoded.get(&stream.obj_num) {
            return Ok(d.clone());
        }
        let list = xref::filters_for(&stream.dict)?;
        // X6: an unsupported filter rejects before any byte of the stream is decoded.
        for (name, _) in &list {
            if !filters::is_supported(name) {
                bail!(Code::UnsupportedFilter, "stream {} uses /{}", stream.obj_num, String::from_utf8_lossy(name));
            }
        }
        let mut cur = self.s[stream.data_start..stream.data_start + stream.data_len].to_vec();
        for (name, parms) in &list {
            cur = filters::apply_filter(name, &cur, parms.as_ref()).map_err(|e| {
                Error::new(e.code, format!("stream {} /{}: {}", stream.obj_num, String::from_utf8_lossy(name), e.detail))
            })?;
        }
        self.decoded.insert(stream.obj_num, cur.clone());
        Ok(cur)
    }

    /// Number of xref sections in the chain (diagnostics).
    pub fn xref_sections(&self) -> usize {
        self.xref.len()
    }
}

/// PDF inheritance: the nearest definition of `key` walking `/Parent` up from `dict`.
pub fn inherited(reader: &mut Reader<'_>, dict: &Dict, key: &str, max_depth: u32) -> Result<Option<Object>> {
    let mut cur = dict.clone();
    for _ in 0..=max_depth {
        if let Some(v) = cur.get_present(key) {
            return Ok(Some(v.clone()));
        }
        let parent = match cur.get_present("/Parent") {
            None => return Ok(None),
            Some(p) => reader.resolve(p)?,
        };
        cur = match parent {
            Object::Dict(d) => d,
            Object::Stream(s) => s.dict,
            _ => return Ok(None),
        };
    }
    bail!(Code::DepthExceeded, "/Parent chain for {key} deeper than {max_depth}");
}

fn parse_objstm_header(stream: &Stream, data: &[u8]) -> Result<ObjectStream> {
    let bad = |why: &str| Error::new(Code::ObjectStreamMalformed, format!("object stream {}: {why}", stream.obj_num));
    if stream.dict.get_name("/Type")? != Some(b"ObjStm".as_slice()) {
        return Err(bad("is not /Type /ObjStm"));
    }
    let n = stream.dict.get_int("/N")?.ok_or_else(|| bad("has no /N"))?;
    let first = stream.dict.get_int("/First")?.ok_or_else(|| bad("has no /First"))?;
    if n < 0 || n > 1_000_000 {
        return Err(bad("/N is out of range"));
    }
    let (n, first) = (n as usize, first as usize);
    if first > data.len() {
        return Err(bad("has a /First beyond the stream data"));
    }
    let mut lx = Lexer::new(data, 0);
    let mut objnums = Vec::with_capacity(n);
    let mut offsets = Vec::with_capacity(n);
    let body_len = data.len() - first;
    for _ in 0..n {
        let num = lx.parse_uint().map_err(|_| bad("header is not N integer pairs"))? as u32;
        // Offsets are relative to `/First`, the start of the object data area.
        let off = lx.parse_uint().map_err(|_| bad("header is not N integer pairs"))? as usize;
        if off > body_len {
            return Err(bad("header offset lies outside the object area"));
        }
        objnums.push(num);
        offsets.push(off);
    }
    lx.skip_ws();
    if lx.pos != first {
        return Err(bad("header does not end at /First"));
    }
    // Offsets must be increasing so that each object's extent is the gap to the next one.
    if offsets.windows(2).any(|w| w[0] >= w[1]) {
        return Err(bad("object offsets are not strictly increasing"));
    }
    Ok(ObjectStream { objnums, offsets, first })
}
