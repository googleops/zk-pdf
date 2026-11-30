//! Signature-dictionary candidates (untrusted hints) and the deterministic choice among them.
//!
//! The relation never searches: `spdf-core` verifies one `o_sig` strictly. This module only
//! *proposes* offsets by scanning the file, and the policy (ruling Q22) picks the first candidate
//! that passes R1–R6, else the first candidate. A wrong hint can only cause a reject.

use spdf_core::cms::HashPolicy;
use spdf_core::lexer;
use spdf_core::object::Dict;
use spdf_core::resolver::Reader;
use spdf_core::sig::SignatureInfo;

/// Every `n g obj` whose dictionary carries `/ByteRange` and `/Contents`.
pub fn candidates(file: &[u8]) -> Vec<usize> {
    let mut out = Vec::new();
    for p in 0..file.len() {
        if !file[p].is_ascii_digit() {
            continue;
        }
        if p > 0 && !lexer::is_ws(file[p - 1]) {
            continue;
        }
        let Some(start) = header_at(file, p) else { continue };
        if let Ok(raw) = lexer::parse_indirect(file, start) {
            if let Some(dict) = object_dict(&raw) {
                // A hint candidate: a signature dictionary, or a dictionary that still carries
                // both bindings (so R2/R3 can report the typed reject). A page dictionary also
                // has a `/Contents` key, hence the `&&`. Offsets are untrusted; the relation
                // verifies each one strictly.
                let has = |k: &[u8]| dict.entries().iter().any(|(n, _)| n == k);
                let is_sig = dict.get_name("/Type").ok().flatten() == Some(b"Sig".as_slice());
                if is_sig || (has(b"ByteRange") && has(b"Contents")) {
                    out.push(start);
                }
            }
        }
    }
    out.sort_unstable();
    out.dedup();
    out
}

fn object_dict(raw: &lexer::RawObject) -> Option<Dict> {
    if let Some(d) = &raw.dict {
        return Some(d.clone());
    }
    raw.body.as_ref().and_then(|b| b.as_dict()).cloned()
}

/// `n g obj` at `pos`.
fn header_at(file: &[u8], pos: usize) -> Option<usize> {
    let mut p = pos;
    let mut digits = 0;
    while p < file.len() && file[p].is_ascii_digit() {
        p += 1;
        digits += 1;
    }
    if digits == 0 || file.get(p) != Some(&b' ') {
        return None;
    }
    p += 1;
    let mut g = 0;
    while p < file.len() && file[p].is_ascii_digit() {
        p += 1;
        g += 1;
    }
    if g == 0 || file.get(p) != Some(&b' ') {
        return None;
    }
    p += 1;
    if file.get(p..p + 3) != Some(b"obj") {
        return None;
    }
    if file.get(p + 3).is_some_and(|b| lexer::is_regular(*b)) {
        return None;
    }
    Some(pos)
}

/// A candidate that passed the structural checks (R1–R6 and R5 without the key binding).
pub struct Structural {
    pub offset: usize,
    pub spki: Vec<u8>,
    pub signature_value: Vec<u8>,
}

/// Run R1–R6 + R5-structure for every candidate (no claim, no key binding).
pub fn structurally_valid(file: &[u8], policy: HashPolicy) -> Vec<Structural> {
    let mut out = Vec::new();
    for offset in candidates(file) {
        let Ok(sig) = SignatureInfo::derive(file, offset) else { continue };
        let Ok(xref) = sig.build_xref(file) else { continue };
        let mut reader = Reader::new(sig.signed_revision(file), sig.contents, xref);
        if sig.check_reachability(&mut reader).is_err() {
            continue;
        }
        let Ok(out_cms) = sig.verify_structure(file, policy) else { continue };
        out.push(Structural { offset, spki: out_cms.spki, signature_value: out_cms.signature_value });
    }
    out
}

/// Ruling Q22: the first structurally valid candidate; else the first candidate (so the reject
/// code comes from the earliest plausible hint).
pub fn choose(file: &[u8], policy: HashPolicy) -> (Option<usize>, Option<Structural>) {
    let valid = structurally_valid(file, policy);
    if let Some(first) = valid.first() {
        return (Some(first.offset), Some(Structural { offset: first.offset, spki: first.spki.clone(), signature_value: first.signature_value.clone() }));
    }
    (candidates(file).first().copied(), None)
}

/// The signer key hash of a structural candidate.
pub fn h_pk_of(s: &Structural) -> [u8; 32] {
    spdf_core::hash::sha256(&s.spki)
}
