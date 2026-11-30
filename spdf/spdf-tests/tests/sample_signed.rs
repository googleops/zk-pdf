//! R1-R6 against real signatures: zkPDF's shipped samples and the D1/D3 corpora.
//!
//! The sample PDFs are not committed (upstream fixtures, MIT); the tests skip when the file is
//! absent so the crate still builds on a bare checkout. Set `SPDF_ZKPDF_SAMPLES` to override the
//! directory.

use spdf_core::cms::HashPolicy;
use spdf_core::lexer;
use spdf_core::sig::SignatureInfo;

fn zkpdf_samples() -> std::path::PathBuf {
    std::env::var("SPDF_ZKPDF_SAMPLES")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| {
            std::path::PathBuf::from("vendor/zkpdf/pdf-utils/sample-pdfs")
        })
}

/// Every `n g obj` whose dictionary has `/ByteRange` and `/Contents`: the `o_sig` candidates.
/// (The relation verifies each candidate strictly; this only proposes offsets.)
fn find_sig_candidates(file: &[u8]) -> Vec<usize> {
    let mut out = Vec::new();
    // Every `n g obj` header, whatever the producer's line endings (CR, LF or CRLF): a header
    // must start the file or follow whitespace.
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
                if is_signature_dict(&dict) {
                    out.push(start);
                }
            }
        }
    }
    out.sort_unstable();
    out.dedup();
    out
}

fn object_dict(raw: &lexer::RawObject) -> Option<spdf_core::object::Dict> {
    if let Some(d) = &raw.dict {
        return Some(d.clone());
    }
    raw.body.as_ref().and_then(|b| b.as_dict()).cloned()
}

fn is_signature_dict(dict: &spdf_core::object::Dict) -> bool {
    let has = |k: &[u8]| dict.entries().iter().any(|(n, _)| n == k);
    has(b"ByteRange") && has(b"Contents")
}

/// `n g obj` at `pos` (digits, space, digits, space, `obj` + delimiter).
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
    let after = file.get(p + 3).copied();
    if after.is_some_and(lexer::is_regular) {
        return None;
    }
    Some(pos)
}

fn check_sample(name: &str, policy: HashPolicy) -> Option<([u8; 32], usize)> {
    let path = zkpdf_samples().join(name);
    let Ok(bytes) = std::fs::read(&path) else { return None };
    let candidates = find_sig_candidates(&bytes);
    assert!(!candidates.is_empty(), "{name}: no signature-dictionary candidate");
    let mut attempts = Vec::new();
    for o_sig in candidates {
        match SignatureInfo::derive(&bytes, o_sig) {
            Ok(sig) => match sig.verify_structure(&bytes, policy) {
                Ok(out) => {
                    let h_pk: [u8; 32] = spdf_core::hash::sha256(&out.spki);
                    let xref = sig.build_xref(&bytes).unwrap_or_else(|e| panic!("{name}: X1: {e}"));
                    let mut reader = spdf_core::resolver::Reader::new(sig.signed_revision(&bytes), sig.contents, xref);
                    sig.check_reachability(&mut reader).unwrap_or_else(|e| panic!("{name}: R6: {e}"));
                    let out2 = sig.verify_cms(&bytes, &h_pk, policy).expect("same CMS under its own h_pk");
                    assert_eq!(out.spki, out2.spki);
                    return Some((h_pk, o_sig));
                }
                Err(e) => attempts.push(format!("{o_sig}: {e}")),
            },
            Err(e) => attempts.push(format!("{o_sig}: {e}")),
        }
    }
    panic!("{name}: no candidate passed R1-R6 under {policy:?}: {attempts:?}")
}

#[test]
fn zkpdf_digitally_signed_sha1() {
    let Some((h_pk, o_sig)) = check_sample("digitally_signed.pdf", HashPolicy::LegacySha1) else {
        eprintln!("skipping: zkPDF sample directory missing");
        return;
    };
    assert_ne!(h_pk, [0u8; 32]);
    // The same document is rejected under hash_policy = strict (SHA-1 digest).
    let bytes = std::fs::read(zkpdf_samples().join("digitally_signed.pdf")).unwrap();
    let sig = SignatureInfo::derive(&bytes, o_sig).expect("R1-R4");
    let e = sig.verify_cms(&bytes, &h_pk, HashPolicy::Strict).unwrap_err();
    assert_eq!(e.code, spdf_core::error::Code::DigestAlgUnsupported);
}

#[test]
fn zkpdf_pades_signed_sha256() {
    let Some((h_pk, _)) = check_sample("pades_signed.pdf", HashPolicy::Strict) else { return };
    assert_ne!(h_pk, [0u8; 32]);
}

/// zkPDF's GST sample is `adbe.pkcs7.sha1` *without* `signedAttrs`: `eContent` is `SHA-1(M)` and
/// the RSA signature covers it (the legacy direct-content form, R5b). It is soundly bound, so
/// SPDF accepts it under `legacy-sha1` and rejects it as `digest_alg_unsupported` under `strict`
/// (the encapsulated digest is SHA-1, and the eContent is the only thing signed).
#[test]
fn zkpdf_gst_certificate_direct_content() {
    let Some((h_pk, _)) = check_sample("GST-certificate.pdf", HashPolicy::LegacySha1) else {
        eprintln!("skipping: zkPDF sample directory missing");
        return;
    };
    assert_ne!(h_pk, [0u8; 32]);
    let bytes = std::fs::read(zkpdf_samples().join("GST-certificate.pdf")).unwrap();
    let o_sig = find_sig_candidates(&bytes)[0];
    let sig = SignatureInfo::derive(&bytes, o_sig).expect("R1-R4");
    let e = sig.verify_cms(&bytes, &h_pk, HashPolicy::Strict).unwrap_err();
    assert_eq!(e.code, spdf_core::error::Code::DigestAlgUnsupported);
}

/// A D1 document signed by pyHanko (RSA-2048/SHA-256, classic xref, AcroForm).
#[test]
fn d1_signed_document() {
    let dir = std::env::var("SPDF_D1_DIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| std::path::PathBuf::from("zk-data/d1"));
    let Ok(entries) = std::fs::read_dir(&dir) else { return };
    let mut names: Vec<_> = entries
        .filter_map(|e| e.ok())
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| n.contains("std14_i0_flate_rsa2048-sha256"))
        .collect();
    names.sort();
    let Some(name) = names.first() else { return };
    let bytes = std::fs::read(dir.join(name)).unwrap();
    let candidates = find_sig_candidates(&bytes);
    assert!(!candidates.is_empty(), "{name}: no signature dictionary");
    let mut errors = Vec::new();
    for o_sig in candidates {
        match SignatureInfo::derive(&bytes, o_sig).and_then(|sig| {
            let out = sig.verify_structure(&bytes, HashPolicy::Strict)?;
            let h_pk = spdf_core::hash::sha256(&out.spki);
            sig.verify_cms(&bytes, &h_pk, HashPolicy::Strict)?;
            let xref = sig.build_xref(&bytes)?;
            let mut reader = spdf_core::resolver::Reader::new(sig.signed_revision(&bytes), sig.contents, xref);
            sig.check_reachability(&mut reader)?;
            Ok(())
        }) {
            Ok(()) => return,
            Err(e) => errors.push(format!("{o_sig}: {e}")),
        }
    }
    panic!("{name}: no candidate passed R1-R6: {errors:?}");
}

/// E5-F1: the El Peruano documents' `/Differences [31 /f.short 149 /bullet]` must decode
/// `f.short` as `f` through the AGL suffix rule. Before the fix code 31 decoded to the empty
/// string and page 1 read `Oiciales` instead of `Oficiales`.
#[test]
fn d2_el_peruano_glyph_name_suffix() {
    let dir = std::env::var("SPDF_D2_DIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| std::path::PathBuf::from("zk-data/d2"));
    let path = dir.join("d2-pe-elperuano-3b778bb7492c.pdf");
    let Ok(bytes) = std::fs::read(&path) else { return };
    let mut text = None;
    for o_sig in find_sig_candidates(&bytes) {
        let Ok(sig) = SignatureInfo::derive(&bytes, o_sig) else { continue };
        let Ok(xref) = sig.build_xref(&bytes) else { continue };
        let mut reader =
            spdf_core::resolver::Reader::new(sig.signed_revision(&bytes), sig.contents, xref);
        let Ok(page) = spdf_core::doc::load_page(&mut reader, 0) else { continue };
        if let Ok(content) = spdf_core::content::extract_page_text(&mut reader, &page) {
            text = Some(content.text);
            break;
        }
    }
    let text = text.expect("page 1 text of the signed revision");
    assert!(text.contains("Oficiales"), "page 1 must contain `Oficiales`; got {text:?}");
}
