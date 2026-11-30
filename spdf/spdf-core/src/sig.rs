//! Signed-revision derivation (spec §3, R1–R6).
//!
//! The signed revision `S = F[0:E]` is a function of the issuer's signature alone: the
//! signature dictionary at the hint offset `o_sig` carries the `/ByteRange` whose numbers are
//! themselves signed bytes (R3), the gap `[b, c)` is exactly its `/Contents` hex string (R2),
//! the CMS inside verifies over `F[0:b] || F[c:E]` under `h_pk` (R5), and the dictionary is the
//! value of a `/FT /Sig` field reachable from the catalog's AcroForm (R6).

use crate::bail;
use crate::cms::{self, HashPolicy};
use crate::error::{Code, Error, Result};
use crate::lexer::{self, Lexer};
use crate::object::{Dict, Object};
use crate::resolver::Reader;
use crate::xref::{Entry, Xref};
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;

/// `/SubFilter` values accepted by R1 when the dictionary has no `/Type /Sig`.
pub const SUPPORTED_SUBFILTERS: &[&[u8]] = &[
    b"adbe.pkcs7.detached",
    b"adbe.pkcs7.sha1",
    b"ETSI.CAdES.detached",
    b"adbe.pkcs7.s4",
];

/// AcroForm `/Kids` descent limit (spec R6: depth <= 8).
pub const MAX_FIELD_DEPTH: u32 = 8;
/// Fields visited before giving up.
const MAX_FIELDS: usize = 4096;
/// The final `startxref` must lie within this many bytes of the end of `S` (spec R4).
pub const STARTXREF_WINDOW: usize = 1024;

pub struct SignatureInfo {
    pub obj_num: u32,
    pub obj_gen: u32,
    /// Hint: offset of `n g obj`.
    pub o_sig: usize,
    /// Offset just after the signature object's `endobj`.
    pub obj_end: usize,
    /// `/ByteRange [a0 b c d]`.
    pub byte_range: [u64; 4],
    /// `[b, c)`: the `/Contents` hex string including its `<` and `>`.
    pub contents: (usize, usize),
    /// Decoded `/Contents` (the CMS, trailing zero padding included).
    pub contents_bytes: Vec<u8>,
    /// `E = c + d`, the length of the signed revision `S`.
    pub e: usize,
    /// Offset of the final `startxref` keyword inside `S`.
    pub startxref_pos: usize,
    /// The `startxref` value (offset of the newest xref section of `S`).
    pub startxref: usize,
}

impl SignatureInfo {
    /// R1–R4 over the presented file `F` and the untrusted hint `o_sig`.
    pub fn derive(f: &[u8], o_sig: usize) -> Result<SignatureInfo> {
        // ---- R1: signature dictionary ------------------------------------------------
        let raw = lexer::parse_indirect(f, o_sig).map_err(|e| Error::new(Code::SigObjectHeader, e.detail))?;
        let body_end = raw.body_end;
        if raw.stream_data_start.is_some() {
            bail!(Code::SigObjectNotDict, "the object at o_sig is a stream, not a signature dictionary");
        }
        let dict = match raw.body {
            Some(Object::Dict(d)) => d,
            Some(_) => bail!(Code::SigObjectNotDict, "the object at o_sig is a {}", raw.body.map(|b| b.type_name()).unwrap_or("null")),
            None => unreachable!(),
        };
        let sig_err = |e: Error| match e.code {
            Code::DictDuplicateKey => Error::new(Code::SigDictDuplicateKey, e.detail),
            _ => e,
        };
        let type_ok = match (dict.get_name("/Type")?, dict.get_present("/Filter"), dict.get_name("/SubFilter")?) {
            (Some(t), _, _) => t == b"Sig",
            (None, Some(_), Some(sf)) => SUPPORTED_SUBFILTERS.iter().any(|s| *s == sf),
            _ => false,
        };
        if !type_ok {
            bail!(Code::SigDictTypeUnsupported, "not /Type /Sig and not a supported /Filter + /SubFilter pair");
        }
        if let Some(sf) = dict.get_name("/SubFilter")? {
            if !SUPPORTED_SUBFILTERS.iter().any(|s| *s == sf) {
                bail!(Code::SigDictTypeUnsupported, "unsupported /SubFilter /{}", String::from_utf8_lossy(sf));
            }
        }
        let byte_range: [u64; 4] = match dict.get_present("/ByteRange") {
            None => bail!(Code::ByteRangeMissing, "the signature dictionary has no /ByteRange"),
            Some(Object::Array(a)) if a.len() == 4 => {
                let mut br = [0u64; 4];
                for (i, v) in a.iter().enumerate() {
                    match v {
                        Object::Int(x) if *x >= 0 => br[i] = *x as u64,
                        _ => bail!(Code::ByteRangeMalformed, "/ByteRange entry {i} is not a non-negative integer"),
                    }
                }
                br
            }
            Some(_) => bail!(Code::ByteRangeMalformed, "/ByteRange is not a direct array of four integers"),
        };
        // The dictionary starts right after the `n g obj` header; its values' spans come from there.
        let mut hdr = Lexer::new(f, o_sig);
        hdr.parse_uint().map_err(|e| Error::new(Code::SigObjectHeader, e.detail))?;
        hdr.parse_uint().map_err(|e| Error::new(Code::SigObjectHeader, e.detail))?;
        hdr.expect_keyword(b"obj").map_err(|e| Error::new(Code::SigObjectHeader, e.detail))?;
        hdr.skip_ws();
        let dict_start = hdr.pos;
        let contents_span = lexer::dict_value_span(f, dict_start, b"Contents").map_err(sig_err)?;
        let (cs, ce) = match contents_span {
            None => bail!(Code::ContentsMissing, "the signature dictionary has no /Contents"),
            Some(span) => span,
        };
        let contents_bytes = match dict.get_present("/Contents") {
            Some(Object::String(s)) => s.clone(),
            _ => bail!(Code::ContentsNotHex, "/Contents is not a string"),
        };
        if f.get(cs) != Some(&b'<') || f.get(ce.wrapping_sub(1)) != Some(&b'>') {
            bail!(Code::ContentsNotHex, "/Contents is not a hex string (starts with {:?})", f.get(cs).map(|b| *b as char));
        }
        let mut lx = Lexer::new(f, body_end);
        lx.skip_ws();
        lx.expect_keyword(b"endobj")
            .map_err(|_| Error::new(Code::SigObjectNotDict, "the signature object has no `endobj`"))?;
        let obj_end = lx.pos;

        // ---- R2: range shape ------------------------------------------------------------
        let [a0, b, c, d] = byte_range;
        if a0 != 0 {
            bail!(Code::ByteRangeShape, "/ByteRange starts at {a0}, not 0");
        }
        if !(0 < b && b < c) {
            bail!(Code::ByteRangeShape, "/ByteRange must satisfy 0 < b < c (b = {b}, c = {c})");
        }
        let e = c.checked_add(d).ok_or_else(|| Error::new(Code::ByteRangeShape, "/ByteRange c + d overflows"))?;
        if e > f.len() as u64 {
            bail!(Code::ByteRangeShape, "/ByteRange c + d = {e} exceeds the file length {}", f.len());
        }
        let e = e as usize;
        let (b, c) = (b as usize, c as usize);
        if f.get(b) != Some(&b'<') || f.get(c - 1) != Some(&b'>') {
            bail!(Code::ByteRangeShape, "the gap [b, c) does not start with `<` and end with `>`");
        }
        if (b, c) != (cs, ce) {
            bail!(
                Code::ByteRangeShape,
                "the gap [{b}, {c}) is not the /Contents hex string [{cs}, {ce})"
            );
        }

        // ---- R3: dictionary inside the signed bytes --------------------------------------
        if o_sig >= b {
            bail!(Code::SigDictInGap, "the signature object starts at {o_sig}, inside or after the gap");
        }
        if obj_end < c || obj_end > e {
            bail!(Code::SigDictInGap, "the signature object ends at {obj_end}, which is not within [c, E] = [{c}, {e}]");
        }

        // ---- R4: revision end --------------------------------------------------------------
        let (startxref_pos, startxref) = find_startxref(&f[..e], e)?;

        Ok(SignatureInfo {
            obj_num: raw.num,
            obj_gen: raw.gen,
            o_sig,
            obj_end,
            byte_range: [a0, b as u64, c as u64, d],
            contents: (b, c),
            contents_bytes,
            e,
            startxref_pos,
            startxref,
        })
    }

    /// `S = F[0:E]`.
    pub fn signed_revision<'a>(&self, f: &'a [u8]) -> &'a [u8] {
        &f[..self.e]
    }

    /// `M = F[0:b] || F[c:E]`, the bytes the CMS messageDigest covers, without concatenation.
    pub fn signed_parts<'a>(&self, f: &'a [u8]) -> [&'a [u8]; 2] {
        [&f[..self.contents.0], &f[self.contents.1..self.e]]
    }

    /// X1 over `S`.
    pub fn build_xref<'a>(&self, f: &'a [u8]) -> Result<Xref<'a>> {
        Xref::build(self.signed_revision(f), self.startxref, self.contents)
    }

    /// R5.
    pub fn verify_cms(&self, f: &[u8], h_pk: &[u8; 32], policy: HashPolicy) -> Result<cms::CmsOutput> {
        let parts = self.signed_parts(f);
        cms::verify_signed_data(&self.contents_bytes, &parts, h_pk, policy)
    }

    /// R5 without the `h_pk` binding (tests and hint tooling; the relation always uses
    /// [`SignatureInfo::verify_cms`]).
    pub fn verify_structure(&self, f: &[u8], policy: HashPolicy) -> Result<cms::CmsOutput> {
        let parts = self.signed_parts(f);
        cms::verify_structure(&self.contents_bytes, &parts, policy)
    }

    /// R6: the signature dictionary is the `/V` of a `/FT /Sig` field reachable from
    /// `Catalog /AcroForm /Fields`, and that field's `/V` resolves to this object at `o_sig`.
    pub fn check_reachability(&self, reader: &mut Reader<'_>) -> Result<()> {
        let root = reader.xref.root()?;
        let catalog = reader.get_ref(root)?;
        let catalog = catalog
            .as_dict()
            .ok_or_else(|| Error::new(Code::CatalogMalformed, format!("the catalog (object {}) is not a dictionary", root.0)))?;
        let acroform = match catalog.get_present("/AcroForm") {
            Some(a) => reader.resolve(a)?,
            None => bail!(Code::SigFieldUnreachable, "the catalog has no /AcroForm"),
        };
        let acroform = acroform
            .as_dict()
            .ok_or_else(|| Error::new(Code::SigFieldUnreachable, "/AcroForm is not a dictionary"))?;
        let fields = match acroform.get_array("/Fields")? {
            Some(f) => f.to_vec(),
            None => bail!(Code::SigFieldUnreachable, "/AcroForm has no /Fields array"),
        };
        let mut stack: Vec<(Object, u32)> = fields.into_iter().rev().map(|o| (o, 0)).collect();
        let mut visited = 0usize;
        let mut wrong_offset: Option<Error> = None;
        while let Some((item, depth)) = stack.pop() {
            if depth > MAX_FIELD_DEPTH {
                bail!(Code::DepthExceeded, "/AcroForm /Fields nests deeper than {MAX_FIELD_DEPTH}");
            }
            visited += 1;
            if visited > MAX_FIELDS {
                bail!(Code::LimitExceeded, "more than {MAX_FIELDS} AcroForm fields");
            }
            let field = reader.resolve(&item)?;
            let Some(dict) = field.as_dict() else { continue };
            let is_sig = matches!(&inherited_ft(reader, dict)?, Some(Object::Name(ft)) if ft.as_slice() == b"Sig");
            if is_sig {
                if let Some(Object::Ref(n, g)) = dict.get_present("/V") {
                    if (*n, *g) == (self.obj_num, self.obj_gen) {
                        match reader.xref.locate(*n)? {
                            Some(Entry::Direct { off, .. }) if off as usize == self.o_sig => return Ok(()),
                            Some(Entry::Direct { off, .. }) => {
                                wrong_offset = Some(Error::new(
                                    Code::SigObjectNotAtHint,
                                    format!("the signature field's /V resolves to object {n} at offset {off}, not at o_sig {}", self.o_sig),
                                ));
                            }
                            _ => {
                                wrong_offset = Some(Error::new(
                                    Code::SigObjectNotAtHint,
                                    format!("object {n} is not a direct object of the signed revision"),
                                ));
                            }
                        }
                    }
                }
            }
            if let Some(kids) = dict.get_array("/Kids")? {
                for kid in kids.iter().rev() {
                    stack.push((kid.clone(), depth + 1));
                }
            }
        }
        Err(wrong_offset.unwrap_or_else(|| Error::new(Code::SigFieldUnreachable, "no /FT /Sig field reachable from /AcroForm /Fields has /V = this signature dictionary")))
    }
}

/// R4: `S` ends with `%%EOF` (+ at most two EOL bytes); the last `startxref` of `S` lies in
/// the final [`STARTXREF_WINDOW`] bytes and is followed by an integer and `%%EOF`.
fn find_startxref(s: &[u8], e: usize) -> Result<(usize, usize)> {
    let bad = |why: &str| Error::new(Code::RevisionEndMalformed, format!("{why} (E = {e})"));
    let mut end = e;
    for _ in 0..2 {
        if s.get(end.wrapping_sub(1)).is_some_and(|b| lexer::is_eol(*b)) {
            end -= 1;
        }
    }
    if end < 5 || &s[end - 5..end] != b"%%EOF" {
        return Err(bad("the signed revision does not end with %%EOF followed by at most two EOL bytes"));
    }
    let window_start = e.saturating_sub(STARTXREF_WINDOW);
    let window = &s[window_start..end - 5];
    let kw_pos = last_occurrence(window, b"startxref").ok_or_else(|| bad("no `startxref` within the final 1024 bytes"))?;
    let pos = window_start + kw_pos;
    let mut lx = Lexer::new(s, pos + b"startxref".len());
    let value = lx.parse_uint().map_err(|_| bad("`startxref` is not followed by an integer"))?;
    // The marker is matched literally: `%` starts a comment in PDF syntax, so the lexer's
    // comment-skipping whitespace scan would eat `%%EOF` itself.
    let mut p = lx.pos;
    while s.get(p).is_some_and(|b| lexer::is_ws(*b)) {
        p += 1;
    }
    let marker_ok = s.get(p..p + 5) == Some(b"%%EOF".as_slice()) && s.get(p + 5).is_none_or(|b| !lexer::is_regular(*b));
    if !marker_ok || p + 5 != end {
        return Err(bad("`startxref <offset>` is not followed by `%%EOF`"));
    }
    Ok((pos, value as usize))
}

/// Last occurrence of `needle` in `hay` (naive; `hay` is at most 1024 bytes).
fn last_occurrence(hay: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.len() > hay.len() {
        return None;
    }
    (0..=hay.len() - needle.len()).rev().find(|&i| &hay[i..i + needle.len()] == needle)
}

/// A field's inherited `/FT`, walking `/Parent` up to [`MAX_FIELD_DEPTH`].
fn inherited_ft(reader: &mut Reader<'_>, dict: &Dict) -> Result<Option<crate::object::Object>> {
    crate::resolver::inherited(reader, dict, "/FT", MAX_FIELD_DEPTH)
}
