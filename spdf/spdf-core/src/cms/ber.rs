//! BER reader and DER writer for the CMS layer (spec §3 R5).
//!
//! The reader allocates nothing: every element is returned as its identifier octet plus a slice
//! of its content octets, following short, long and indefinite (`80 … 00 00`) lengths. The writer
//! emits the canonical definite-length DER that CMS signatures are computed over
//! (`DER(SET OF signedAttrs)`) and that the test kit uses to build its certificates.
//!
//! Only what CMS needs is accepted: a single identifier octet (low tag numbers), and at most
//! [`MAX_DEPTH`] nested constructed values. Every failure is a [`BerError`]; the CMS layer maps
//! it to a reject code.

use crate::error::{Code, Error};
use alloc::format;
use alloc::vec;
use alloc::vec::Vec;
use core::fmt;

/// Maximum nesting depth of constructed values.
pub const MAX_DEPTH: usize = 32;

/// Identifier octet: class (bits 8–7), constructed (bit 6), tag number (bits 5–1).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Tag(pub u8);

impl Tag {
    pub const BOOLEAN: Tag = Tag(0x01);
    pub const INTEGER: Tag = Tag(0x02);
    pub const BIT_STRING: Tag = Tag(0x03);
    pub const OCTET_STRING: Tag = Tag(0x04);
    pub const NULL: Tag = Tag(0x05);
    pub const OID: Tag = Tag(0x06);
    pub const UTF8_STRING: Tag = Tag(0x0C);
    pub const SEQUENCE: Tag = Tag(0x30);
    pub const SET: Tag = Tag(0x31);
    pub const UTC_TIME: Tag = Tag(0x17);
    pub const GENERALIZED_TIME: Tag = Tag(0x18);

    /// Context-specific tag `number`; `constructed` selects `A0|n` over `80|n`.
    pub const fn context(number: u8, constructed: bool) -> Tag {
        Tag(0x80 | number | if constructed { 0x20 } else { 0 })
    }

    pub const fn is_constructed(self) -> bool {
        self.0 & 0x20 != 0
    }
}

/// Why an element could not be read.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BerKind {
    /// The input ends inside an identifier, a length or a value.
    Truncated,
    /// Identifier octet `0x00` (end-of-contents) or `0x1F`+ (high tag numbers): never needed.
    BadIdentifier(u8),
    /// Reserved `0xFF`, more than four length octets, or a length that does not fit.
    BadLength,
    /// Indefinite length on a primitive value.
    IndefinitePrimitive,
    /// No `00 00` at an element boundary before the end of the enclosing value.
    MissingEndOfContents,
    /// Element nesting exceeds [`MAX_DEPTH`].
    TooDeep,
    /// Another element (or none) stands where `expected` was required.
    UnexpectedTag { expected: Tag, found: Option<Tag> },
    /// An element stands after the last field of an enclosing value.
    Trailing,
    /// The content octets do not encode a value of the element's type.
    BadValue(&'static str),
}

/// A BER/DER failure, with the offset of the offending octet in the original input.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BerError {
    pub kind: BerKind,
    pub offset: usize,
}

impl fmt::Display for BerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        use BerKind::*;
        match self.kind {
            Truncated => write!(f, "truncated"),
            BadIdentifier(b) => write!(f, "identifier octet 0x{b:02x} is not supported"),
            BadLength => write!(f, "invalid length"),
            IndefinitePrimitive => write!(f, "indefinite length on a primitive value"),
            MissingEndOfContents => write!(f, "indefinite length without end-of-contents"),
            TooDeep => write!(f, "nesting deeper than {MAX_DEPTH}"),
            UnexpectedTag { expected, found } => match found {
                Some(t) => write!(f, "expected tag 0x{:02x}, found 0x{:02x}", expected.0, t.0),
                None => write!(f, "expected tag 0x{:02x}, found end of value", expected.0),
            },
            Trailing => write!(f, "unexpected element after the last field"),
            BadValue(what) => write!(f, "malformed {what}"),
        }?;
        write!(f, " at offset {}", self.offset)
    }
}

impl BerError {
    /// Turn the failure into a typed reject whose detail names the enclosing structure.
    pub fn into_error(self, code: Code, context: &str) -> Error {
        Error::new(code, format!("{context}: {self}"))
    }
}

/// One decoded element.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Tlv<'a> {
    pub tag: Tag,
    pub content: &'a [u8],
    /// Offset of the identifier octet in the original input.
    pub start: usize,
    /// Identifier and length octets.
    pub header_len: usize,
    /// Everything the element occupies in the input, including its end-of-contents octets.
    pub encoded_len: usize,
    depth: usize,
}

impl<'a> Tlv<'a> {
    /// A reader positioned at the first child of this (constructed) element.
    pub fn children(&self) -> Reader<'a> {
        Reader { buf: self.content, base: self.start + self.header_len, pos: 0, depth: self.depth + 1 }
    }

    /// The element itself if it carries `tag`, else [`BerKind::UnexpectedTag`].
    pub fn with_tag(self, tag: Tag) -> Result<Self, BerError> {
        if self.tag == tag {
            Ok(self)
        } else {
            Err(BerError {
                kind: BerKind::UnexpectedTag { expected: tag, found: Some(self.tag) },
                offset: self.start,
            })
        }
    }

    fn bad(&self, what: &'static str) -> BerError {
        BerError { kind: BerKind::BadValue(what), offset: self.start }
    }

    /// Content octets of an INTEGER as an unsigned magnitude (sign octet removed). Negative
    /// integers are rejected: nothing in CMS is negative.
    pub fn uint_bytes(&self) -> Result<&'a [u8], BerError> {
        let c = self.with_tag(Tag::INTEGER)?.content;
        if c.is_empty() {
            return Err(self.bad("INTEGER (empty)"));
        }
        if c[0] & 0x80 != 0 {
            return Err(self.bad("INTEGER (negative)"));
        }
        Ok(if c.len() > 1 && c[0] == 0 { &c[1..] } else { c })
    }

    /// Content octets of an OBJECT IDENTIFIER, checked to be a complete base-128 encoding.
    pub fn oid(&self) -> Result<&'a [u8], BerError> {
        let c = self.with_tag(Tag::OID)?.content;
        if c.is_empty() || c[0] == 0x80 || c[0] & 0x80 != 0 {
            return Err(self.bad("OBJECT IDENTIFIER"));
        }
        if c.last().unwrap() & 0x80 != 0 {
            return Err(self.bad("OBJECT IDENTIFIER (truncated arc)"));
        }
        Ok(c)
    }
}

/// A cursor over the elements of one value.
#[derive(Debug, Clone)]
pub struct Reader<'a> {
    buf: &'a [u8],
    /// Offset of `buf[0]` in the original input (diagnostics only).
    base: usize,
    pos: usize,
    depth: usize,
}

impl<'a> Reader<'a> {
    pub fn new(buf: &'a [u8]) -> Self {
        Reader { buf, base: 0, pos: 0, depth: 0 }
    }

    /// Offset of the next element in the original input.
    pub fn position(&self) -> usize {
        self.base + self.pos
    }

    /// The not yet read octets.
    pub fn rest(&self) -> &'a [u8] {
        &self.buf[self.pos..]
    }

    pub fn at_end(&self) -> bool {
        self.pos == self.buf.len()
    }

    fn error_at(&self, pos: usize, kind: BerKind) -> BerError {
        BerError { kind, offset: self.base + pos }
    }

    fn err(&self, kind: BerKind) -> BerError {
        self.error_at(self.pos, kind)
    }

    fn octet(&mut self) -> Result<u8, BerError> {
        let b = self.buf.get(self.pos).copied().ok_or_else(|| self.err(BerKind::Truncated))?;
        self.pos += 1;
        Ok(b)
    }

    /// Tag of the next element, `None` at the end of the value.
    pub fn peek(&self) -> Result<Option<Tag>, BerError> {
        match self.buf.get(self.pos) {
            None => Ok(None),
            Some(&id) if id == 0x00 || id & 0x1F == 0x1F => Err(self.err(BerKind::BadIdentifier(id))),
            Some(&id) => Ok(Some(Tag(id))),
        }
    }

    /// Read the next element (at the end of the value this is [`BerKind::Truncated`]).
    pub fn next(&mut self) -> Result<Tlv<'a>, BerError> {
        let start = self.pos;
        if self.depth > MAX_DEPTH {
            return Err(self.error_at(start, BerKind::TooDeep));
        }
        let id = self.octet()?;
        if id == 0x00 || id & 0x1F == 0x1F {
            return Err(self.error_at(start, BerKind::BadIdentifier(id)));
        }
        let tag = Tag(id);
        let first = self.octet()?;
        let content_start = self.pos;
        let (content, header_len) = match first {
            0x80 => {
                if !tag.is_constructed() {
                    return Err(self.error_at(start, BerKind::IndefinitePrimitive));
                }
                self.skip_indefinite()?;
                let content = &self.buf[content_start..self.pos];
                self.pos += 2;
                (content, 2)
            }
            0xFF => return Err(self.error_at(start + 1, BerKind::BadLength)),
            0x81..=0xFE => {
                let len = self.long_len(first, start + 1)?;
                let body_at = self.pos;
                self.end_after(len)?;
                self.pos += len;
                (&self.buf[body_at..self.pos], body_at - start)
            }
            _ => {
                self.end_after(first as usize)?;
                self.pos += first as usize;
                (&self.buf[content_start..self.pos], 2)
            }
        };
        Ok(Tlv {
            tag,
            content,
            start: self.base + start,
            header_len,
            encoded_len: self.pos - start,
            depth: self.depth,
        })
    }

    /// Read the octets of a long-form length (its first octet is `first`, at `len_at`).
    fn long_len(&mut self, first: u8, len_at: usize) -> Result<usize, BerError> {
        let n = (first & 0x7F) as usize;
        if n > 4 {
            return Err(self.error_at(len_at, BerKind::BadLength));
        }
        if self.pos + n > self.buf.len() {
            return Err(self.err(BerKind::Truncated));
        }
        let mut len = 0usize;
        for &b in &self.buf[self.pos..self.pos + n] {
            len = (len << 8) | b as usize;
        }
        self.pos += n;
        Ok(len)
    }

    /// Check that `len` more octets exist; the cursor stays at the start of the value.
    fn end_after(&self, len: usize) -> Result<(), BerError> {
        match self.pos.checked_add(len) {
            Some(end) if end <= self.buf.len() => Ok(()),
            _ => Err(self.err(BerKind::Truncated)),
        }
    }

    /// Walk the children of an indefinite-length value up to (not including) its `00 00`.
    fn skip_indefinite(&mut self) -> Result<(), BerError> {
        let mut level = 1usize;
        loop {
            if self.depth + level > MAX_DEPTH {
                return Err(self.err(BerKind::TooDeep));
            }
            if self.buf.get(self.pos..self.pos + 2) == Some(&[0x00, 0x00]) {
                level -= 1;
                if level == 0 {
                    return Ok(());
                }
                self.pos += 2;
                continue;
            }
            let child = self.pos;
            let missing = |r: &Self| r.error_at(child, BerKind::MissingEndOfContents);
            let id = self.octet().map_err(|_| missing(self))?;
            if id == 0x00 {
                // A lone end-of-contents octet where an identifier was due: the value never ends.
                return Err(missing(self));
            }
            if id & 0x1F == 0x1F {
                return Err(self.error_at(child, BerKind::BadIdentifier(id)));
            }
            let first = self.octet().map_err(|_| missing(self))?;
            if first == 0x80 {
                if id & 0x20 == 0 {
                    return Err(self.error_at(child, BerKind::IndefinitePrimitive));
                }
                level += 1;
                continue;
            }
            let len = match first {
                0xFF => return Err(self.error_at(child + 1, BerKind::BadLength)),
                0x81..=0xFE => self.long_len(first, child + 1)?,
                _ => first as usize,
            };
            self.end_after(len)?;
            self.pos += len;
        }
    }

    /// Read the next element, `None` at the end of the value.
    pub fn next_opt(&mut self) -> Result<Option<Tlv<'a>>, BerError> {
        match self.peek()? {
            None => Ok(None),
            Some(_) => self.next().map(Some),
        }
    }

    /// Read the next element, which must carry `tag`.
    pub fn expect(&mut self, tag: Tag) -> Result<Tlv<'a>, BerError> {
        match self.peek()? {
            None => Err(self.err(BerKind::UnexpectedTag { expected: tag, found: None })),
            Some(found) if found == tag => self.next(),
            Some(found) => Err(self.error_at(self.pos, BerKind::UnexpectedTag { expected: tag, found: Some(found) })),
        }
    }

    /// Read the next element if it carries `tag` (otherwise nothing is consumed).
    pub fn expect_opt(&mut self, tag: Tag) -> Result<Option<Tlv<'a>>, BerError> {
        match self.peek()? {
            Some(t) if t == tag => self.next().map(Some),
            _ => Ok(None),
        }
    }

    /// Require that every element of the value has been read.
    pub fn expect_end(&self) -> Result<(), BerError> {
        if self.at_end() {
            Ok(())
        } else {
            Err(self.err(BerKind::Trailing))
        }
    }
}

impl<'a> IntoIterator for Reader<'a> {
    type Item = Result<Tlv<'a>, BerError>;
    type IntoIter = Iter<'a>;

    fn into_iter(self) -> Iter<'a> {
        Iter(self)
    }
}

/// Iterator over the elements of a value (see [`Reader::into_iter`]).
#[derive(Debug, Clone)]
pub struct Iter<'a>(Reader<'a>);

impl<'a> Iterator for Iter<'a> {
    type Item = Result<Tlv<'a>, BerError>;

    fn next(&mut self) -> Option<Self::Item> {
        self.0.next_opt().transpose()
    }
}

/// Content octets of the object identifier `s` (dotted decimal, at most 16 arcs).
///
/// Usable in `const` items, where a malformed literal or an OID outside the ASN.1 arc rules
/// (`X.Y` with `X <= 2`, and `Y <= 39` when `X < 2`) fails to compile.
pub const fn oid_content(s: &str) -> ([u8; 32], usize) {
    let b = s.as_bytes();
    let mut arcs = [0u32; 16];
    let mut count = 0usize;
    let mut i = 0usize;
    while i < b.len() {
        let mut v: u32 = 0;
        let mut digits = 0usize;
        while i < b.len() && b[i] != b'.' {
            let d = b[i];
            if d < b'0' || d > b'9' {
                panic!("oid: expected a digit");
            }
            v = match v.checked_mul(10) {
                Some(v) => match v.checked_add((d - b'0') as u32) {
                    Some(v) => v,
                    None => panic!("oid: arc overflow"),
                },
                None => panic!("oid: arc overflow"),
            };
            i += 1;
            digits += 1;
        }
        if digits == 0 {
            panic!("oid: empty arc");
        }
        arcs[count] = v;
        count += 1;
        if i < b.len() {
            i += 1;
            if i == b.len() {
                panic!("oid: trailing dot");
            }
        }
    }
    if count < 2 {
        panic!("oid: at least two arcs");
    }
    if arcs[0] > 2 || (arcs[0] < 2 && arcs[1] > 39) {
        panic!("oid: arc out of range");
    }
    let mut out = [0u8; 32];
    let mut n = push_arc(&mut out, 0, arcs[0] * 40 + arcs[1]);
    let mut i = 2;
    while i < count {
        n = push_arc(&mut out, n, arcs[i]);
        i += 1;
    }
    (out, n)
}

/// Append the base-128 encoding of `v` to `out[n..]`; returns the new length.
const fn push_arc(out: &mut [u8; 32], n: usize, v: u32) -> usize {
    let mut little = [0u8; 5];
    let mut len = 0usize;
    let mut x = v;
    loop {
        little[len] = (x & 0x7F) as u8;
        len += 1;
        x >>= 7;
        if x == 0 {
            break;
        }
    }
    let mut i = len;
    while i > 0 {
        i -= 1;
        out[n + len - 1 - i] = if i == 0 { little[i] } else { little[i] | 0x80 };
    }
    n + len
}

/// Content octets of the object identifier `s` for run-time use (panics on a malformed string;
/// meant for literals).
pub fn encode_oid(s: &str) -> Vec<u8> {
    let (buf, len) = oid_content(s);
    buf[..len].to_vec()
}

/// Append the definite, minimal-length encoding of a `len`-octet value.
pub fn push_len(out: &mut Vec<u8>, len: usize) {
    if len < 0x80 {
        out.push(len as u8);
        return;
    }
    let be = (len as u64).to_be_bytes();
    let skip = be.iter().take_while(|&&b| b == 0).count();
    out.push(0x80 | (8 - skip) as u8);
    out.extend_from_slice(&be[skip..]);
}

/// Append `tag`, its length and `content`.
pub fn push_tlv(out: &mut Vec<u8>, tag: Tag, content: &[u8]) {
    out.push(tag.0);
    push_len(out, content.len());
    out.extend_from_slice(content);
}

/// `tag || len || content`.
pub fn tlv(tag: Tag, content: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(content.len() + 6);
    push_tlv(&mut out, tag, content);
    out
}

/// `tag || len || parts concatenated`: the encoding of a structured value.
pub fn composite(tag: Tag, parts: &[&[u8]]) -> Vec<u8> {
    let len = parts.iter().map(|p| p.len()).sum();
    let mut out = Vec::with_capacity(len + 6);
    out.push(tag.0);
    push_len(&mut out, len);
    for p in parts {
        out.extend_from_slice(p);
    }
    out
}

/// Concatenation of `parts` (the content of a value whose elements were built separately).
pub fn concat(parts: &[&[u8]]) -> Vec<u8> {
    let mut out = Vec::with_capacity(parts.iter().map(|p| p.len()).sum());
    for p in parts {
        out.extend_from_slice(p);
    }
    out
}

/// `[number] EXPLICIT inner`.
pub fn explicit(number: u8, inner: &[u8]) -> Vec<u8> {
    composite(Tag::context(number, true), &[inner])
}

/// `INTEGER` with the non-negative value `magnitude` (big-endian, no sign octet).
pub fn integer(magnitude: &[u8]) -> Vec<u8> {
    let digits = match magnitude.iter().position(|&b| b != 0) {
        Some(i) => &magnitude[i..],
        None => &[0x00],
    };
    let mut content = Vec::with_capacity(digits.len() + 1);
    if digits[0] & 0x80 != 0 {
        content.push(0x00);
    }
    content.extend_from_slice(digits);
    tlv(Tag::INTEGER, &content)
}

/// `BIT STRING` holding `bytes` with no unused bits.
pub fn bit_string(bytes: &[u8]) -> Vec<u8> {
    let mut content = Vec::with_capacity(bytes.len() + 1);
    content.push(0x00);
    content.extend_from_slice(bytes);
    tlv(Tag::BIT_STRING, &content)
}

/// `SET OF` the (unsorted) encodings in `items`, sorted lexicographically as DER requires.
/// The sort is stable, so equal elements keep their relative order.
pub fn set_of(items: Vec<Vec<u8>>) -> Vec<u8> {
    let mut items = items;
    items.sort();
    let parts: Vec<&[u8]> = items.iter().map(|v| v.as_slice()).collect();
    composite(Tag::SET, &parts)
}

/// `AlgorithmIdentifier ::= SEQUENCE { algorithm OID, parameters ANY OPTIONAL }`.
pub fn algorithm_identifier(oid: &[u8], parameters: Option<&[u8]>) -> Vec<u8> {
    let oid_tlv = tlv(Tag::OID, oid);
    let mut parts = vec![oid_tlv.as_slice()];
    if let Some(p) = parameters {
        parts.push(p);
    }
    composite(Tag::SEQUENCE, &parts)
}

/// The canonical DER encoding of `tlv`: every length definite and minimal, recursively.
///
/// Primitive content octets are copied unchanged and child order is preserved (sorting is the
/// caller's business: only `SET`/`SET OF` are sorted in DER, and only the caller knows the
/// type). Children are validated as they are visited, so this fails on a constructed value
/// whose content is not a sequence of well-formed elements.
pub fn canonical(tlv: &Tlv) -> Result<Vec<u8>, BerError> {
    let mut out = Vec::with_capacity(tlv.encoded_len);
    write_canonical(&mut out, tlv)?;
    Ok(out)
}

fn write_canonical(out: &mut Vec<u8>, tlv: &Tlv) -> Result<(), BerError> {
    if !tlv.tag.is_constructed() {
        push_tlv(out, tlv.tag, tlv.content);
        return Ok(());
    }
    let mut body = Vec::with_capacity(tlv.content.len());
    for child in tlv.children() {
        write_canonical(&mut body, &child?)?;
    }
    push_tlv(out, tlv.tag, &body);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use alloc::string::ToString;
    use alloc::vec;

    /// SEQUENCE { INTEGER 5, [0] { [0] IMPLICIT OCTET STRING "ab" }, SET {} } with one
    /// long-form (non-minimal) length.
    const DER: &[u8] = &[0x30, 0x81, 0x0B, 0x02, 0x01, 0x05, 0xA0, 0x04, 0x80, 0x02, b'a', b'b', 0x31, 0x00];
    /// The same value in minimal DER.
    const CANONICAL: &[u8] = &[0x30, 0x0B, 0x02, 0x01, 0x05, 0xA0, 0x04, 0x80, 0x02, b'a', b'b', 0x31, 0x00];
    /// The same value with every constructed element in indefinite-length BER form, followed by
    /// a stray end-of-contents pair (what a padded hex string may leave behind).
    const BER_INDEFINITE: &[u8] = &[
        0x30, 0x80, 0x02, 0x01, 0x05, 0xA0, 0x80, 0x80, 0x02, b'a', b'b', 0x00, 0x00, 0x31, 0x80,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    ];

    fn read_all(input: &[u8]) -> Vec<Tlv<'_>> {
        Reader::new(input).into_iter().map(|t| t.unwrap()).collect()
    }

    /// Read every element of `input` recursively; the first failure anywhere.
    fn validate(input: &[u8]) -> Result<(), BerError> {
        fn walk(r: &mut Reader) -> Result<(), BerError> {
            while let Some(t) = r.next_opt()? {
                if t.tag.is_constructed() {
                    walk(&mut t.children())?;
                }
            }
            Ok(())
        }
        walk(&mut Reader::new(input))
    }

    #[test]
    fn reads_short_and_long_lengths() {
        let seq = read_all(DER)[0];
        assert_eq!(seq.tag, Tag::SEQUENCE);
        assert_eq!((seq.start, seq.header_len, seq.encoded_len), (0, 3, DER.len()));
        let children: Vec<Tlv<'_>> = seq.children().into_iter().map(|t| t.unwrap()).collect();
        let tags: Vec<Tag> = children.iter().map(|t| t.tag).collect();
        assert_eq!(tags, [Tag::INTEGER, Tag::context(0, true), Tag::SET]);
        assert_eq!((children[0].start, children[0].content), (3, &[0x05][..]));
        assert_eq!(children[0].uint_bytes().unwrap(), [5]);
        assert_eq!((children[1].start, children[1].content), (6, &[0x80, 0x02, b'a', b'b'][..]));
        assert_eq!(read_all(children[1].content)[0].content, b"ab");
        assert!(children[1].with_tag(Tag::OCTET_STRING).is_err());
        assert!(children[2].content.is_empty());
        assert_eq!(canonical(&seq).unwrap(), CANONICAL);
    }

    #[test]
    fn indefinite_lengths_are_followed_and_canonicalised() {
        let mut top = Reader::new(BER_INDEFINITE);
        let outer = top.next().unwrap();
        assert_eq!(outer.encoded_len, 19);
        assert_eq!(top.rest(), [0x00, 0x00]);
        let mut r = outer.children();
        assert_eq!(r.next().unwrap().uint_bytes().unwrap(), [5]);
        let parts = r.next().unwrap();
        assert_eq!((parts.tag, parts.start, parts.header_len, parts.encoded_len), (Tag::context(0, true), 5, 2, 8));
        // Content runs up to (not including) the inner `00 00`.
        assert_eq!(parts.content, &[0x80, 0x02, b'a', b'b']);
        assert_eq!(read_all(parts.content).len(), 1);
        assert_eq!(r.next().unwrap().tag, Tag::SET);
        assert!(r.expect_end().is_ok());
        assert_eq!(canonical(&outer).unwrap(), CANONICAL);
    }

    #[test]
    fn long_form_lengths_may_be_non_minimal() {
        let input = [0x04, 0x82, 0x00, 0x02, 0xAA, 0xBB, 0x02, 0x01, 0x00];
        let items = read_all(&input);
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].content, [0xAA, 0xBB]);
        assert_eq!((items[0].header_len, items[0].encoded_len), (4, 6));
        assert_eq!(items[1].uint_bytes().unwrap(), [0x00]);
        assert_eq!(items[1].start, 6);
        assert_eq!(canonical(&items[0]).unwrap(), [0x04, 0x02, 0xAA, 0xBB]);
    }

    #[test]
    fn empty_input_is_exhausted_not_an_error() {
        let mut r = Reader::new(&[]);
        assert!(r.peek().unwrap().is_none());
        assert!(r.next_opt().unwrap().is_none());
        assert!(r.at_end());
        assert_eq!(r.next().unwrap_err().kind, BerKind::Truncated);
        assert_eq!(r.expect(Tag::SET).unwrap_err().kind, BerKind::UnexpectedTag { expected: Tag::SET, found: None });
        assert!(r.expect_end().is_ok());
    }

    #[test]
    fn every_truncation_is_reported() {
        for cut in 0..DER.len() {
            assert_eq!(Reader::new(&DER[..cut]).next().unwrap_err().kind, BerKind::Truncated, "cut at {cut}");
        }
        for cut in 0..19 {
            let kind = Reader::new(&BER_INDEFINITE[..cut]).next().unwrap_err().kind;
            assert!(matches!(kind, BerKind::Truncated | BerKind::MissingEndOfContents), "cut at {cut}: {kind:?}");
        }
        // A definite child that overruns its indefinite parent.
        assert_eq!(validate(&[0x30, 0x80, 0x02, 0x05, 0x01, 0x00, 0x00]).unwrap_err().kind, BerKind::Truncated);
        // A definite child that overruns its definite parent.
        assert_eq!(validate(&[0x30, 0x03, 0x02, 0x05, 0x01]).unwrap_err(), BerError { kind: BerKind::Truncated, offset: 4 });
    }

    #[test]
    fn failures_carry_the_offending_offset() {
        let cases: &[(&[u8], BerKind, usize)] = &[
            // End-of-contents octet where an element should start.
            (&[0x30, 0x02, 0x00, 0x00], BerKind::BadIdentifier(0x00), 2),
            // High tag number form.
            (&[0x1F, 0x01, 0x00], BerKind::BadIdentifier(0x1F), 0),
            (&[0x30, 0x02, 0xBF, 0x01], BerKind::BadIdentifier(0xBF), 2),
            // Reserved length octet, five length octets.
            (&[0x04, 0xFF], BerKind::BadLength, 1),
            (&[0x04, 0x85, 0, 0, 0, 0, 0x01], BerKind::BadLength, 1),
            (&[0x30, 0x02, 0x04, 0x85], BerKind::BadLength, 3),
            // Indefinite length on a primitive value.
            (&[0x04, 0x80, 0x00, 0x00], BerKind::IndefinitePrimitive, 0),
            (&[0x30, 0x80, 0x04, 0x80, 0x00, 0x00, 0x00, 0x00], BerKind::IndefinitePrimitive, 2),
            // Indefinite value that never ends.
            (&[0x30, 0x80, 0x02, 0x01, 0x00], BerKind::MissingEndOfContents, 5),
            (&[0x30, 0x80, 0x02, 0x01, 0x01, 0x00], BerKind::MissingEndOfContents, 5),
            // Length octets or value beyond the end of the input.
            (&[0x04, 0x81, 0x7F, 0x00], BerKind::Truncated, 3),
            (&[0x04, 0x82, 0x00], BerKind::Truncated, 2),
        ];
        for &(input, kind, offset) in cases {
            let err = validate(input).unwrap_err();
            assert_eq!(err, BerError { kind, offset }, "input {input:02x?}");
            assert!(err.to_string().ends_with(&format!("at offset {offset}")), "{err}");
        }
        let unexpected = |found| BerError { kind: BerKind::UnexpectedTag { expected: Tag::SET, found }, offset: 4 };
        assert_eq!(unexpected(Some(Tag::INTEGER)).to_string(), "expected tag 0x31, found 0x02 at offset 4");
        assert_eq!(unexpected(None).to_string(), "expected tag 0x31, found end of value at offset 4");
        assert_eq!(unexpected(None).into_error(Code::CmsMalformed, "signerInfos").to_string(), "cms_malformed (signerInfos: expected tag 0x31, found end of value at offset 4)");
    }

    #[test]
    fn inner_offsets_are_absolute() {
        // Outer SEQUENCE at 0 (header 4); inner OCTET STRING at 4, NULL at 8.
        let input = [0x30, 0x82, 0x00, 0x06, 0x04, 0x02, 0x01, 0x02, 0x05, 0x00];
        let outer = Reader::new(&input).next().unwrap();
        assert_eq!((outer.start, outer.header_len), (0, 4));
        let mut inner = outer.children();
        assert_eq!(inner.position(), 4);
        assert_eq!(inner.next().unwrap().start, 4);
        assert_eq!(
            inner.expect(Tag::INTEGER).unwrap_err(),
            BerError { kind: BerKind::UnexpectedTag { expected: Tag::INTEGER, found: Some(Tag::NULL) }, offset: 8 }
        );
        assert_eq!(inner.position(), 8);
        assert_eq!(inner.rest(), [0x05, 0x00]);
        assert_eq!(inner.expect(Tag::NULL).unwrap().content, []);
        assert!(inner.expect_end().is_ok());
        // Element after the last field.
        let mut r = Reader::new(&[0x02, 0x01, 0x01, 0x02, 0x01, 0x02]);
        r.next().unwrap();
        assert_eq!(r.expect_end().unwrap_err(), BerError { kind: BerKind::Trailing, offset: 3 });
    }

    #[test]
    fn expect_opt_only_consumes_the_requested_tag() {
        let mut r = Reader::new(&[0xA0, 0x03, 0x02, 0x01, 0x01, 0xA1, 0x00]);
        assert!(r.expect_opt(Tag::context(1, true)).unwrap().is_none());
        let got = r.expect_opt(Tag::context(0, true)).unwrap().unwrap();
        assert_eq!(got.children().next().unwrap().uint_bytes().unwrap(), [1]);
        assert!(r.expect_opt(Tag::context(0, true)).unwrap().is_none());
        assert_eq!(r.expect(Tag::context(1, true)).unwrap().content, []);
        assert!(r.at_end());
    }

    #[test]
    fn nesting_is_bounded() {
        let mut deep = tlv(Tag::NULL, &[]);
        for _ in 0..MAX_DEPTH {
            deep = composite(Tag::SEQUENCE, &[&deep]);
        }
        // MAX_DEPTH nested values are fine; one more is rejected.
        assert!(validate(&deep).is_ok());
        let one_more = composite(Tag::SEQUENCE, &[&deep]);
        assert_eq!(validate(&one_more).unwrap_err().kind, BerKind::TooDeep);

        // The same bound applies to indefinite lengths nested inside one skipped value.
        let mut nested = tlv(Tag::NULL, &[]);
        for _ in 0..MAX_DEPTH {
            nested = [vec![0x30, 0x80], nested, vec![0x00, 0x00]].concat();
        }
        assert!(validate(&nested).is_ok());
        let one_more = [vec![0x30, 0x80], nested, vec![0x00, 0x00]].concat();
        assert_eq!(validate(&one_more).unwrap_err().kind, BerKind::TooDeep);
    }

    #[test]
    fn integer_and_oid_values_are_validated() {
        fn int_of(buf: &[u8]) -> Result<Tlv<'_>, BerError> {
            Reader::new(buf).next()
        }
        fn oid_of(buf: &[u8]) -> Result<&[u8], BerError> {
            Reader::new(buf).next().unwrap().oid()
        }
        let mut buf = tlv(Tag::INTEGER, &[0x00]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap(), [0x00]);
        buf = tlv(Tag::INTEGER, &[0x00, 0x7F, 0x00]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap(), [0x7F, 0x00]);
        buf = tlv(Tag::INTEGER, &[0x00, 0x80]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap(), [0x80]);
        buf = tlv(Tag::INTEGER, &[0x7F]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap(), [0x7F]);
        buf = tlv(Tag::INTEGER, &[0x80]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap_err().kind, BerKind::BadValue("INTEGER (negative)"));
        buf = tlv(Tag::INTEGER, &[]);
        assert_eq!(int_of(&buf).unwrap().uint_bytes().unwrap_err().kind, BerKind::BadValue("INTEGER (empty)"));
        buf = tlv(Tag::INTEGER, &[0x01]);
        assert_eq!(int_of(&buf).unwrap().oid().unwrap_err().kind, BerKind::UnexpectedTag { expected: Tag::OID, found: Some(Tag::INTEGER) });
        buf = tlv(Tag::OID, &[0x55]);
        assert_eq!(Reader::new(&buf).next().unwrap().with_tag(Tag::INTEGER).unwrap_err().kind, BerKind::UnexpectedTag { expected: Tag::INTEGER, found: Some(Tag::OID) });
        assert_eq!(oid_of(&tlv(Tag::OID, &[0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D])).unwrap(), [0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D]);
        assert_eq!(oid_of(&tlv(Tag::OID, &[])).unwrap_err().kind, BerKind::BadValue("OBJECT IDENTIFIER"));
        assert_eq!(oid_of(&tlv(Tag::OID, &[0x80])).unwrap_err().kind, BerKind::BadValue("OBJECT IDENTIFIER"));
        assert_eq!(oid_of(&tlv(Tag::OID, &[0x81])).unwrap_err().kind, BerKind::BadValue("OBJECT IDENTIFIER"));
        assert_eq!(oid_of(&tlv(Tag::OID, &[0x60, 0x86])).unwrap_err().kind, BerKind::BadValue("OBJECT IDENTIFIER (truncated arc)"));
        assert_eq!(oid_of(&tlv(Tag::OID, &[0x60, 0x86, 0x48])).unwrap(), [0x60, 0x86, 0x48]);
    }

    #[test]
    fn oid_encoder_matches_known_vectors() {
        assert_eq!(encode_oid("1.2.840.113549.1.7.2"), [0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x07, 0x02]);
        assert_eq!(encode_oid("2.16.840.1.101.3.4.2.1"), [0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01]);
        assert_eq!(encode_oid("1.3.14.3.2.26"), [0x2B, 0x0E, 0x03, 0x02, 0x1A]);
        assert_eq!(encode_oid("2.5.29.14"), [0x55, 0x1D, 0x0E]);
        assert_eq!(encode_oid("2.999.1"), [0x88, 0x37, 0x01]);
        assert_eq!(encode_oid("0.39"), [0x27]);
        assert_eq!(encode_oid("1.2.840.113549.1.1.1"), [0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x01, 0x01]);
        assert_eq!(encode_oid("2.16.840.1.101.3.4.2.3"), [0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x03]);
        assert_eq!(encode_oid("1.2.840.10045.4.3.2"), [0x2A, 0x86, 0x48, 0xCE, 0x3D, 0x04, 0x03, 0x02]);
        assert_eq!(tlv(Tag::OID, &encode_oid("1.2.840.113549.1.9.4")), [0x06, 0x09, 0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x09, 0x04]);
    }

    #[test]
    fn der_writer_produces_minimal_lengths() {
        assert_eq!(tlv(Tag::NULL, &[]), [0x05, 0x00]);
        let big = vec![0x41u8; 0x100];
        let encoded = tlv(Tag::OCTET_STRING, &big);
        assert_eq!(&encoded[..4], [0x04, 0x82, 0x01, 0x00]);
        let decoded = Reader::new(&encoded).next().unwrap();
        assert_eq!(decoded.content, &big[..]);
        assert_eq!(canonical(&decoded).unwrap(), encoded);

        let huge = vec![0u8; 70_000];
        let encoded = tlv(Tag::OCTET_STRING, &huge);
        assert_eq!(&encoded[..5], [0x04, 0x83, 0x01, 0x11, 0x70]);

        assert_eq!(integer(&[0x00]), [0x02, 0x01, 0x00]);
        assert_eq!(integer(&[]), [0x02, 0x01, 0x00]);
        assert_eq!(integer(&[0x00, 0x00, 0x7F]), [0x02, 0x01, 0x7F]);
        assert_eq!(integer(&[0x80, 0x00]), [0x02, 0x03, 0x00, 0x80, 0x00]);
        assert_eq!(integer(&[0x01, 0x00, 0x00, 0x00, 0x00]), [0x02, 0x05, 0x01, 0x00, 0x00, 0x00, 0x00]);
        assert_eq!(explicit(0, &[0x02, 0x01, 0x02]), [0xA0, 0x03, 0x02, 0x01, 0x02]);
        assert_eq!(bit_string(&[0xAA]), [0x03, 0x02, 0x00, 0xAA]);
        assert_eq!(bit_string(&[]), [0x03, 0x01, 0x00]);
        assert_eq!(composite(Tag::context(3, true), &[&[0x30, 0x00]]), [0xA3, 0x02, 0x30, 0x00]);
        assert_eq!(concat(&[&[0x01], &[0x02, 0x03]]), [0x01, 0x02, 0x03]);
        assert_eq!(algorithm_identifier(&[0x55, 0x04, 0x03], Some(&[0x05, 0x00])), [0x30, 0x07, 0x06, 0x03, 0x55, 0x04, 0x03, 0x05, 0x00]);
        assert_eq!(algorithm_identifier(&[0x55, 0x04, 0x03], None), [0x30, 0x05, 0x06, 0x03, 0x55, 0x04, 0x03]);
    }

    #[test]
    fn set_of_sorts_by_encoded_bytes() {
        let items = vec![vec![0x30, 0x02, 0x02, 0x01], vec![0x30, 0x01, 0x00], vec![0x30, 0x02, 0x01, 0x01]];
        assert_eq!(set_of(items), [0x31, 0x0B, 0x30, 0x01, 0x00, 0x30, 0x02, 0x01, 0x01, 0x30, 0x02, 0x02, 0x01]);
        // The length octets take part in the comparison (DER compares whole encodings).
        let items = vec![vec![0x30, 0x03, 0x02, 0x01, 0x01], vec![0x30, 0x02, 0x02, 0x01]];
        assert_eq!(set_of(items), [0x31, 0x09, 0x30, 0x02, 0x02, 0x01, 0x30, 0x03, 0x02, 0x01, 0x01]);
        assert_eq!(set_of(vec![]), [0x31, 0x00]);
    }

    #[test]
    fn canonical_keeps_child_order_and_primitive_bytes() {
        // SEQUENCE { [1] IMPLICIT SET OF { INTEGER 3, INTEGER 1 }, OID 2.5.4 } in BER with
        // indefinite lengths and a non-minimal length: order and bytes are preserved, lengths
        // become definite and minimal.
        let input = [
            0x30, 0x80, 0xA1, 0x80, 0x02, 0x81, 0x01, 0x03, 0x02, 0x01, 0x01, 0x00, 0x00, 0x06,
            0x02, 0x55, 0x04, 0x00, 0x00,
        ];
        let top = Reader::new(&input).next().unwrap();
        assert_eq!(
            canonical(&top).unwrap(),
            [0x30, 0x0C, 0xA1, 0x06, 0x02, 0x01, 0x03, 0x02, 0x01, 0x01, 0x06, 0x02, 0x55, 0x04]
        );
        // A constructed value with a truncated child is rejected.
        let broken = Reader::new(&[0x30, 0x03, 0x02, 0x05, 0x01]).next().unwrap();
        assert_eq!(canonical(&broken).unwrap_err().kind, BerKind::Truncated);
        // A primitive element keeps its content octets; its length becomes minimal.
        let prim = Reader::new(&[0x04, 0x81, 0x01, 0xAA]).next().unwrap();
        assert_eq!(canonical(&prim).unwrap(), [0x04, 0x01, 0xAA]);
    }
}
