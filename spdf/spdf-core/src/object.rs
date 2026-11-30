//! PDF object values produced by the lexer.
//!
//! Objects are plain owned values. Indirect references stay unresolved (`Object::Ref`) until the
//! resolver (spec §4 X2–X4) follows them through the signed revision's xref chain.

use crate::error::{Code, Result};
use crate::bail;
use alloc::string::String;
use alloc::vec::Vec;
use core::fmt;

/// A dictionary entry key: the name bytes without the leading `/`.
pub type Key = [u8];

/// Convenience for building keys from literals: `key(b"/Type")` -> `b"Type"`.
#[inline]
pub fn key(name: &str) -> Vec<u8> {
    debug_assert!(name.starts_with('/'));
    name[1..].as_bytes().to_vec()
}

/// An ordered dictionary. Duplicate keys are rejected by the lexer (spec: strict, no repair).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Dict {
    entries: Vec<(Vec<u8>, Object)>,
}

impl Dict {
    pub fn new() -> Self {
        Dict { entries: Vec::new() }
    }

    #[inline]
    pub fn entries(&self) -> &[(Vec<u8>, Object)] {
        &self.entries
    }

    pub fn get(&self, name: &str) -> Option<&Object> {
        debug_assert!(name.starts_with('/'));
        let k = &name.as_bytes()[1..];
        self.entries.iter().find(|(n, _)| n == k).map(|(_, v)| v)
    }

    /// `get`, but a present `null` counts as absent (PDF: `null` is the same as a missing entry).
    pub fn get_present(&self, name: &str) -> Option<&Object> {
        match self.get(name) {
            Some(Object::Null) | None => None,
            Some(v) => Some(v),
        }
    }

    pub fn require(&self, name: &str) -> Result<&Object> {
        self.get_present(name).ok_or_else(|| missing(name))
    }

    /// Like [`Dict::get`] with a raw key (no leading `/`), for resource names.
    pub fn get_named(&self, key: &[u8]) -> Option<&Object> {
        self.entries.iter().find(|(n, _)| n == key).map(|(_, v)| v)
    }

    /// [`Dict::get_present`] with a raw key.
    pub fn get_named_present(&self, key: &[u8]) -> Option<&Object> {
        match self.get_named(key) {
            Some(Object::Null) | None => None,
            Some(v) => Some(v),
        }
    }

    pub fn get_name(&self, name: &str) -> Result<Option<&[u8]>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Name(n)) => Ok(Some(n)),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not a name", &name[1..]),
        }
    }

    pub fn get_int(&self, name: &str) -> Result<Option<i64>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Int(i)) => Ok(Some(*i)),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not an integer", &name[1..]),
        }
    }

    pub fn get_bool(&self, name: &str) -> Result<Option<bool>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Bool(b)) => Ok(Some(*b)),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not a boolean", &name[1..]),
        }
    }

    pub fn get_array(&self, name: &str) -> Result<Option<&[Object]>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Array(a)) => Ok(Some(a)),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not an array", &name[1..]),
        }
    }

    pub fn get_dict(&self, name: &str) -> Result<Option<&Dict>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Dict(d)) => Ok(Some(d)),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not a dictionary", &name[1..]),
        }
    }

    pub fn get_ref(&self, name: &str) -> Result<Option<(u32, u32)>> {
        match self.get_present(name) {
            None => Ok(None),
            Some(Object::Ref(n, g)) => Ok(Some((*n, *g))),
            Some(_) => bail!(Code::ObjectMalformed, "/{} is not an indirect reference", &name[1..]),
        }
    }

    /// Insert or replace (used only by builders, never by the reader).
    pub fn insert(&mut self, name: &str, value: Object) {
        let k = key(name);
        if let Some(slot) = self.entries.iter_mut().find(|(n, _)| *n == k) {
            slot.1 = value;
        } else {
            self.entries.push((k, value));
        }
    }
}

impl Dict {
    /// Whether `key` (bytes without the leading `/`) is present.
    pub fn contains(&self, key: &[u8]) -> bool {
        self.entries.iter().any(|(n, _)| n == key)
    }

    /// Append an entry (the lexer has already checked for duplicates).
    pub fn push(&mut self, key: Vec<u8>, value: Object) {
        self.entries.push((key, value));
    }
}

/// A stream object: dictionary plus the location of its raw (still encoded) bytes in `S`.
/// Decoding is done by the resolver, which enforces X6 on `[data_start, data_start + data_len)`.
#[derive(Debug, Clone, PartialEq)]
pub struct Stream {
    pub dict: Dict,
    pub obj_num: u32,
    pub obj_gen: u32,
    pub data_start: usize,
    pub data_len: usize,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Object {
    Null,
    Bool(bool),
    Int(i64),
    Real(f64),
    /// Decoded name bytes (without `/`, `#xx` resolved).
    Name(Vec<u8>),
    /// Decoded string bytes.
    String(Vec<u8>),
    Array(Vec<Object>),
    Dict(Dict),
    Stream(Stream),
    /// `n g R`
    Ref(u32, u32),
}

impl From<bool> for Object {
    fn from(b: bool) -> Self {
        Object::Bool(b)
    }
}
impl From<i64> for Object {
    fn from(v: i64) -> Self {
        Object::Int(v)
    }
}
impl From<f64> for Object {
    fn from(v: f64) -> Self {
        Object::Real(v)
    }
}


fn missing(name: &str) -> crate::error::Error {
    crate::error::Error::new(Code::ObjectMalformed, alloc::format!("/{} is missing or null", &name[1..]))
}
impl Object {
    pub fn as_dict(&self) -> Option<&Dict> {
        match self {
            Object::Dict(d) => Some(d),
            Object::Stream(s) => Some(&s.dict),
            _ => None,
        }
    }

    pub fn as_array(&self) -> Option<&[Object]> {
        match self {
            Object::Array(a) => Some(a),
            _ => None,
        }
    }

    pub fn as_int(&self) -> Option<i64> {
        match self {
            Object::Int(i) => Some(*i),
            _ => None,
        }
    }

    /// Numeric value; integers widen to f64 losslessly up to 2^53.
    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Object::Int(i) => Some(*i as f64),
            Object::Real(r) => Some(*r),
            _ => None,
        }
    }

    pub fn as_name(&self) -> Option<&[u8]> {
        match self {
            Object::Name(n) => Some(n),
            _ => None,
        }
    }

    pub fn as_string(&self) -> Option<&[u8]> {
        match self {
            Object::String(s) => Some(s),
            _ => None,
        }
    }

    pub fn as_ref(&self) -> Option<(u32, u32)> {
        match self {
            Object::Ref(n, g) => Some((*n, *g)),
            _ => None,
        }
    }

    pub fn is_null(&self) -> bool {
        matches!(self, Object::Null)
    }

    /// `/Type`-style name accessor for dictionaries.
    pub fn dict_name(&self, name: &str) -> Option<&[u8]> {
        self.as_dict()?.get_present(name)?.as_name()
    }

    pub fn type_name(&self) -> &'static str {
        match self {
            Object::Null => "null",
            Object::Bool(_) => "boolean",
            Object::Int(_) => "integer",
            Object::Real(_) => "real",
            Object::Name(_) => "name",
            Object::String(_) => "string",
            Object::Array(_) => "array",
            Object::Dict(_) => "dictionary",
            Object::Stream(_) => "stream",
            Object::Ref(..) => "reference",
        }
    }
}

impl fmt::Display for Object {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Object::Null => f.write_str("null"),
            Object::Bool(b) => write!(f, "{}", b),
            Object::Int(i) => write!(f, "{}", i),
            Object::Real(r) => write!(f, "{}", r),
            Object::Name(n) => write!(f, "/{}", String::from_utf8_lossy(n)),
            Object::String(s) => write!(f, "string({} bytes)", s.len()),
            Object::Array(a) => write!(f, "array({})", a.len()),
            Object::Dict(d) => write!(f, "dict({} entries)", d.entries().len()),
            Object::Stream(s) => write!(f, "stream({} bytes)", s.data_len),
            Object::Ref(n, g) => write!(f, "{} {} R", n, g),
        }
    }
}
