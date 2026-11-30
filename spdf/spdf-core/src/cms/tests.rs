//! Unit tests for R5: every accept path and every reject code of `verify_signed_data`.

use super::testkit::{Defect, HashChoice, SignOpts, TestPki};
use super::{verify_signed_data, HashPolicy};
use crate::error::Code;
use alloc::vec;
use alloc::vec::Vec;
use std::sync::LazyLock;

static KEY: LazyLock<rsa::RsaPrivateKey> = LazyLock::new(|| rsa::RsaPrivateKey::new(&mut rand::thread_rng(), 2048).expect("key"));
static OTHER_KEY: LazyLock<rsa::RsaPrivateKey> = LazyLock::new(|| rsa::RsaPrivateKey::new(&mut rand::thread_rng(), 2048).expect("key"));

fn key() -> &'static rsa::RsaPrivateKey {
    &KEY
}

fn other_key() -> &'static rsa::RsaPrivateKey {
    &OTHER_KEY
}

fn pki() -> TestPki {
    TestPki::from_private_key(key().clone(), 1)
}

fn code(cms: &[u8], parts: &[&[u8]], h_pk: &[u8; 32], policy: HashPolicy) -> Code {
    match verify_signed_data(cms, parts, h_pk, policy) {
        Ok(_) => Code::SigObjectHeader, // never an accept code; tests compare against this sentinel
        Err(e) => e.code,
    }
}

const M: &[u8] = b"%PDF-1.7 the signed bytes of the document";

#[test]
fn valid_sha256_signature_verifies() {
    let p = pki();
    let cms = p.sign(&[M], &SignOpts::default());
    let out = verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::Strict).expect("valid");
    assert_eq!(out.spki, p.spki);
    assert_eq!(out.signature_value.len(), rsa::traits::PublicKeyParts::size(key()));
    assert_eq!(code(&cms, &[M], &p.h_pk, HashPolicy::Strict), Code::SigObjectHeader);
}

#[test]
fn multi_part_message_equals_one_part() {
    let p = pki();
    let cms = p.sign(&[M], &SignOpts::default());
    let split = [&M[..10], &M[10..30], &M[30..]];
    assert!(verify_signed_data(&cms, &split, &p.h_pk, HashPolicy::Strict).is_ok());
    let joined = [&M[..]];
    assert!(verify_signed_data(&cms, &joined, &p.h_pk, HashPolicy::LegacySha1).is_ok());
    // A different split of different bytes fails the digest.
    let wrong = [&M[..20], b"other bytes"];
    assert_eq!(code(&cms, &wrong, &p.h_pk, HashPolicy::Strict), Code::DigestMismatch);
}

#[test]
fn ber_indefinite_and_shuffled_attributes_verify() {
    let p = pki();
    for (indefinite, shuffle) in [(true, false), (false, true), (true, true)] {
        let cms = p.sign(&[M], &SignOpts { ber_indefinite: indefinite, shuffle_attrs: shuffle, ..SignOpts::default() });
        let out = verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::Strict).expect("valid");
        assert_eq!(out.spki, p.spki);
    }
}

#[test]
fn trailing_zero_padding_is_ignored() {
    let p = pki();
    let cms = p.sign(&[M], &SignOpts { padding: 4096 - 1600, ..SignOpts::default() });
    assert!(verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::Strict).is_ok());
    let with_zeros_stripped = &cms[..cms.iter().rposition(|&b| b != 0).unwrap() + 1];
    assert!(verify_signed_data(with_zeros_stripped, &[M], &p.h_pk, HashPolicy::Strict).is_ok());
}

#[test]
fn hash_policies() {
    let p = pki();
    for (choice, strict_ok) in [(HashChoice::Sha1, false), (HashChoice::Sha256, true), (HashChoice::Sha384, true), (HashChoice::Sha512, true)] {
        let cms = p.sign(&[M], &SignOpts { hash: choice, ..SignOpts::default() });
        let strict = verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::Strict);
        assert_eq!(strict.is_ok(), strict_ok, "{choice:?} under strict");
        assert!(verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::LegacySha1).is_ok(), "{choice:?} under legacy-sha1");
        if !strict_ok {
            assert_eq!(strict.unwrap_err().code, Code::DigestAlgUnsupported);
        }
    }
}

#[test]
fn reject_codes() {
    let p = pki();
    let extra = TestPki::from_private_key(other_key().clone(), 2);
    let cases: Vec<(SignOpts, Code)> = vec![
        (SignOpts::default(), Code::SigObjectHeader),
        (SignOpts { defect: Defect::DigestMismatch, ..SignOpts::default() }, Code::DigestMismatch),
        (SignOpts { defect: Defect::TwoSigners, ..SignOpts::default() }, Code::CmsSignerCount),
        (SignOpts { defect: Defect::NoSignedAttrs, ..SignOpts::default() }, Code::CmsNoSignedAttrs),
        (SignOpts { defect: Defect::NoContentTypeAttr, ..SignOpts::default() }, Code::CmsSignedAttrsIncomplete),
        (SignOpts { defect: Defect::TamperSignature, ..SignOpts::default() }, Code::SignatureInvalid),
        (SignOpts { defect: Defect::ForeignKey(other_key().clone()), ..SignOpts::default() }, Code::SignatureInvalid),
        (SignOpts { defect: Defect::UnknownSid, ..SignOpts::default() }, Code::CmsSignerCertNotFound),
        (SignOpts { defect: Defect::Sha224, ..SignOpts::default() }, Code::DigestAlgUnsupported),
        (SignOpts { defect: Defect::Pss, ..SignOpts::default() }, Code::SignatureAlgUnsupported),
        (SignOpts { defect: Defect::NonDetached, ..SignOpts::default() }, Code::DigestMismatch),
        (SignOpts { defect: Defect::TrailingGarbage, ..SignOpts::default() }, Code::CmsMalformed),
    ];
    for (opts, expected) in cases {
        let cms = p.sign(&[M], &opts);
        assert_eq!(code(&cms, &[M], &p.h_pk, HashPolicy::LegacySha1), expected, "{:?}", opts.defect_label());
    }
    // The many-certificates rule: unrelated embedded certificates never reject.
    let cms = p.sign(&[M], &SignOpts { extra_certs: vec![extra.cert_der.clone(); 5], ..SignOpts::default() });
    assert!(verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::Strict).is_ok());
    // A wrong h_pk with the genuine certificate.
    assert_eq!(code(&cms, &[M], &extra.h_pk, HashPolicy::Strict), Code::SignerKeyMismatch);
}

#[test]
fn sha1_envelope_signatures() {
    let p = pki();
    // messageDigest over the encapsulated SHA-1(M) (the CMS convention).
    let cms = p.sign(&[M], &SignOpts { envelope_sha1: true, hash: HashChoice::Sha1, ..SignOpts::default() });
    let out = verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::LegacySha1).expect("valid envelope");
    assert_eq!(out.spki, p.spki);
    // An envelope's content digest is SHA-1, so the strict policy rejects it.
    assert_eq!(code(&cms, &[M], &p.h_pk, HashPolicy::Strict), Code::DigestAlgUnsupported);
    // The envelope must be over *this* M.
    assert_eq!(code(&cms, &[b"another document"], &p.h_pk, HashPolicy::LegacySha1), Code::DigestMismatch);
    // A SHA-256 digest over SHA-1(M) is still a SHA-1 content binding: strict rejects it.
    let cms256 = p.sign(&[M], &SignOpts { envelope_sha1: true, hash: HashChoice::Sha256, ..SignOpts::default() });
    assert!(verify_signed_data(&cms256, &[M], &p.h_pk, HashPolicy::LegacySha1).is_ok());
    assert_eq!(code(&cms256, &[M], &p.h_pk, HashPolicy::Strict), Code::DigestAlgUnsupported);
}

/// `adbe.pkcs7.sha1` writers that omit `signedAttrs`: the RSA signature covers eContent = SHA-1(M).
#[test]
fn direct_content_envelope_without_signed_attrs() {
    let p = pki();
    let opts = SignOpts { envelope_sha1: true, defect: Defect::NoSignedAttrs, hash: HashChoice::Sha1, ..SignOpts::default() };
    let cms = p.sign(&[M], &opts);
    let out = verify_signed_data(&cms, &[M], &p.h_pk, HashPolicy::LegacySha1).expect("direct content form");
    assert_eq!(out.spki, p.spki);
    assert_eq!(code(&cms, &[M], &p.h_pk, HashPolicy::Strict), Code::DigestAlgUnsupported);
    // The signature must be over *this* M's digest.
    assert_eq!(code(&cms, &[b"another document"], &p.h_pk, HashPolicy::LegacySha1), Code::DigestMismatch);
    // A different key cannot satisfy the h_pk binding.
    let other = TestPki::from_private_key(other_key().clone(), 9);
    assert_eq!(code(&cms, &[M], &other.h_pk, HashPolicy::LegacySha1), Code::SignerKeyMismatch);
    // No signedAttrs and no content: still rejected.
    let bare = p.sign(&[M], &SignOpts { defect: Defect::NoSignedAttrs, ..SignOpts::default() });
    assert_eq!(code(&bare, &[M], &p.h_pk, HashPolicy::LegacySha1), Code::CmsNoSignedAttrs);
}

#[test]
fn malformed_inputs() {
    let p = pki();
    let valid = p.sign(&[M], &SignOpts::default());
    let empty_pk = [0u8; 32];
    assert_eq!(code(b"", &[M], &empty_pk, HashPolicy::Strict), Code::CmsMalformed);
    assert_eq!(code(b"\x30\x80", &[M], &empty_pk, HashPolicy::Strict), Code::CmsMalformed);
    assert_eq!(code(&valid[..valid.len() / 2], &[M], &empty_pk, HashPolicy::Strict), Code::CmsMalformed);
    // Not a ContentInfo of id-signedData: an OCTET STRING wrapper.
    let not_signed = [vec![0x04, valid.len() as u8], valid.clone()].concat();
    assert_eq!(code(&not_signed, &[M], &empty_pk, HashPolicy::Strict), Code::CmsMalformed);
    // contentType replaced by id-data (1.2.840.113549.1.7.1): flip the last arc byte of the
    // first OID, which is the ContentInfo contentType (id-signedData = ...1.7.2).
    let mut wrong_type = valid.clone();
    let pos = wrong_type
        .windows(11)
        .position(|w| w == [0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x07, 0x02])
        .expect("signedData OID");
    wrong_type[pos + 10] = 0x01;
    assert_eq!(code(&wrong_type, &[M], &empty_pk, HashPolicy::Strict), Code::CmsNotSignedData);
}

impl SignOpts {
    fn defect_label(&self) -> &'static str {
        match self.defect {
            Defect::None => "none",
            Defect::DigestMismatch => "digest",
            Defect::TwoSigners => "two signers",
            Defect::NoSignedAttrs => "no signed attrs",
            Defect::NoContentTypeAttr => "no content type",
            Defect::TamperSignature => "tampered",
            Defect::ForeignKey(_) => "foreign key",
            Defect::UnknownSid => "unknown sid",
            Defect::Sha224 => "sha224",
            Defect::Pss => "pss",
            Defect::NonDetached => "non detached",
            Defect::TrailingGarbage => "trailing garbage",
        }
    }
}

