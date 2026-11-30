//! Test-only builders for signed fixtures (feature `testkit`, or unit tests): a minimal X.509
//! certificate and a CMS `SignedData` signed with a caller-supplied RSA key. Nothing here is
//! compiled into the guest or the native verifier.

use super::ber::{self, Tag, Tlv};
use alloc::vec;
use alloc::vec::Vec;
use rsa::pkcs1v15::SigningKey;
use rsa::signature::{SignatureEncoding, Signer};
use rsa::traits::PublicKeyParts;
use sha2::{Digest, Sha256};

/// An issuer for fixtures: key, certificate and the public `h_pk`.
pub struct TestPki {
    pub key: rsa::RsaPrivateKey,
    pub cert_der: Vec<u8>,
    pub spki: Vec<u8>,
    pub h_pk: [u8; 32],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HashChoice {
    Sha1,
    Sha256,
    Sha384,
    Sha512,
}

/// What to break in a fixture (each maps to one reject code).
#[derive(Clone)]
pub enum Defect {
    None,
    DigestMismatch,
    TwoSigners,
    NoSignedAttrs,
    NoContentTypeAttr,
    TamperSignature,
    /// A different key signs while the certificate stays.
    ForeignKey(rsa::RsaPrivateKey),
    UnknownSid,
    Sha224,
    Pss,
    NonDetached,
    TrailingGarbage,
}

pub struct SignOpts {
    pub hash: HashChoice,
    pub defect: Defect,
    /// Re-encode every constructed element with an indefinite length (BER).
    pub ber_indefinite: bool,
    /// Emit the signed attributes in reverse order inside `signedAttrs`.
    pub shuffle_attrs: bool,
    pub extra_certs: Vec<Vec<u8>>,
    /// Trailing zero bytes appended to the CMS (as in a padded `/Contents`).
    pub padding: usize,
    /// Emit `adbe.pkcs7.sha1`-style encapsulated content: `eContent = SHA-1(M)` and the signed
    /// attributes cover that digest.
    pub envelope_sha1: bool,
}

impl Default for SignOpts {
    fn default() -> Self {
        SignOpts {
            hash: HashChoice::Sha256,
            defect: Defect::None,
            ber_indefinite: false,
            shuffle_attrs: false,
            extra_certs: Vec::new(),
            padding: 0,
            envelope_sha1: false,
        }
    }
}

fn oid_bytes(s: &str) -> Vec<u8> {
    let (buf, len) = ber::oid_content(s);
    buf[..len].to_vec()
}

impl TestPki {
    /// Build the certificate for `key` (serial `serial`, with a subjectKeyIdentifier extension).
    pub fn from_private_key(key: rsa::RsaPrivateKey, serial: u64) -> TestPki {
        let spki = spki_der(&key);
        let h_pk: [u8; 32] = Sha256::digest(&spki).into();
        let cert_der = certificate(&spki, serial);
        TestPki { key, cert_der, spki, h_pk }
    }

    /// Build a CMS `SignedData` over `message_parts`.
    pub fn sign(&self, message_parts: &[&[u8]], opts: &SignOpts) -> Vec<u8> {
        // adbe.pkcs7.sha1: the CMS content is SHA-1(M) and messageDigest covers that content.
        let envelope: Option<Vec<u8>> = if opts.envelope_sha1 { Some(spdf_sha1(message_parts)) } else { None };
        let digest_parts_input: Option<[&[u8]; 1]> = envelope.as_ref().map(|c| [c.as_slice()]);
        let digest = match &digest_parts_input {
            Some(parts) => digest_parts(opts.hash, parts),
            None => digest_parts(opts.hash, message_parts),
        };
        let digest_oid: &[u8] = match opts.hash {
            HashChoice::Sha1 => &oid_bytes("1.3.14.3.2.26"),
            HashChoice::Sha256 => &oid_bytes("2.16.840.1.101.3.4.2.1"),
            HashChoice::Sha384 => &oid_bytes("2.16.840.1.101.3.4.2.2"),
            HashChoice::Sha512 => &oid_bytes("2.16.840.1.101.3.4.2.3"),
        };
        let digest_oid = if matches!(opts.defect, Defect::Sha224) { oid_bytes("2.16.840.1.101.3.4.2.4") } else { digest_oid.to_vec() };
        let digest = if matches!(opts.defect, Defect::Sha224) { sha2::Sha224::digest(message_parts.concat()).to_vec() } else { digest };
        let digest = if matches!(opts.defect, Defect::DigestMismatch) { let mut d = digest.clone(); d[0] ^= 1; d } else { digest };

        let content_type = ber::composite(
            Tag::SEQUENCE,
            &[&ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.9.3")), &ber::tlv(Tag::SET, &ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.7.1")))],
        );
        let message_digest = ber::composite(
            Tag::SEQUENCE,
            &[&ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.9.4")), &ber::tlv(Tag::SET, &ber::tlv(Tag::OCTET_STRING, &digest))],
        );
        let signing_time = ber::composite(
            Tag::SEQUENCE,
            &[&ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.9.5")), &ber::tlv(Tag::SET, &ber::tlv(Tag::UTC_TIME, b"250101000000Z"))],
        );
        let mut attrs: Vec<Vec<u8>> = vec![content_type.clone(), message_digest.clone(), signing_time];
        if matches!(opts.defect, Defect::NoContentTypeAttr) {
            attrs.remove(0);
        }
        let mut sorted = attrs.clone();
        sorted.sort();
        let in_order = if opts.shuffle_attrs { attrs.into_iter().rev().collect() } else { sorted.clone() };
        let der_signed_attrs = ber::set_of(sorted);

        let signer_key = match &opts.defect {
            Defect::ForeignKey(k) => k.clone(),
            _ => self.key.clone(),
        };
        // Without signedAttrs, CMS signs the content itself (the adbe.pkcs7.sha1 form).
        let signed_payload = if matches!(opts.defect, Defect::NoSignedAttrs) {
            envelope.clone().unwrap_or_default()
        } else {
            der_signed_attrs
        };
        let mut signature = sign_with(&signer_key, opts.hash, &signed_payload);
        if matches!(opts.defect, Defect::TamperSignature) {
            let last = signature.len() - 1;
            signature[last] ^= 1;
        }
        let serial: u64 = if matches!(opts.defect, Defect::UnknownSid) { 2 } else { 1 };
        let (sig_alg_oid, sig_alg_params) = if matches!(opts.defect, Defect::Pss) {
            (oid_bytes("1.2.840.113549.1.1.10"), Some(ber::tlv(Tag::NULL, &[])))
        } else if matches!(opts.defect, Defect::Sha224) {
            (oid_bytes("1.2.840.113549.1.1.14"), Some(ber::tlv(Tag::NULL, &[])))
        } else {
            (oid_bytes("1.2.840.113549.1.1.1"), Some(ber::tlv(Tag::NULL, &[])))
        };
        let digest_alg = ber::algorithm_identifier(&digest_oid, Some(&ber::tlv(Tag::NULL, &[])));
        let sig_alg = ber::algorithm_identifier(&sig_alg_oid, sig_alg_params.as_deref());
        let mut signer = Vec::new();
        ber::push_tlv(&mut signer, Tag::INTEGER, &[1]);
        signer.extend_from_slice(&ber::composite(
            Tag::SEQUENCE,
            &[&name(), &ber::integer(&serial.to_be_bytes())],
        ));
        signer.extend_from_slice(&digest_alg);
        if !matches!(opts.defect, Defect::NoSignedAttrs) {
            signer.extend_from_slice(&ber::composite(Tag::context(0, true), &in_order.iter().map(|v| v.as_slice()).collect::<Vec<_>>()));
        }
        signer.extend_from_slice(&sig_alg);
        signer.extend_from_slice(&ber::tlv(Tag::OCTET_STRING, &signature));
        let signer = ber::tlv(Tag::SEQUENCE, &signer);

        let mut certs: Vec<Vec<u8>> = vec![self.cert_der.clone()];
        certs.extend(opts.extra_certs.iter().cloned());
        let mut sd = Vec::new();
        ber::push_tlv(&mut sd, Tag::INTEGER, &[1]);
        sd.extend_from_slice(&ber::tlv(Tag::SET, &digest_alg));
        let mut encap = ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.7.1"));
        match &envelope {
            Some(c) => encap.extend_from_slice(&ber::explicit(0, &ber::tlv(Tag::OCTET_STRING, c))),
            None => {
                if matches!(opts.defect, Defect::NonDetached) {
                    encap.extend_from_slice(&ber::explicit(0, &ber::tlv(Tag::OCTET_STRING, b"payload")));
                }
            }
        }
        sd.extend_from_slice(&ber::tlv(Tag::SEQUENCE, &encap));
        sd.extend_from_slice(&ber::composite(Tag::context(0, true), &certs.iter().map(|v| v.as_slice()).collect::<Vec<_>>()));
        let signers = if matches!(opts.defect, Defect::TwoSigners) { [signer.as_slice(), signer.as_slice()].concat() } else { signer.clone() };
        sd.extend_from_slice(&ber::tlv(Tag::SET, &signers));
        let signed_data = ber::tlv(Tag::SEQUENCE, &sd);
        let mut info = ber::tlv(Tag::OID, &oid_bytes("1.2.840.113549.1.7.2"));
        info.extend_from_slice(&ber::explicit(0, &signed_data));
        let mut out = ber::tlv(Tag::SEQUENCE, &info);
        if opts.ber_indefinite {
            let tlv = ber::Reader::new(&out).next().unwrap();
            let mut re = Vec::new();
            indefinite(&tlv, &mut re).unwrap();
            out = re;
        }
        if matches!(opts.defect, Defect::TrailingGarbage) {
            out.push(0x42);
        }
        out.resize(out.len() + opts.padding, 0);
        out
    }
}

fn spdf_sha1(parts: &[&[u8]]) -> Vec<u8> {
    let mut h = sha1::Sha1::new();
    for p in parts {
        h.update(p);
    }
    h.finalize().to_vec()
}

fn sign_with(key: &rsa::RsaPrivateKey, hash: HashChoice, msg: &[u8]) -> Vec<u8> {
    match hash {
        HashChoice::Sha1 => SigningKey::<sha1::Sha1>::new(key.clone()).sign(msg).to_bytes().to_vec(),
        HashChoice::Sha256 => SigningKey::<sha2::Sha256>::new(key.clone()).sign(msg).to_bytes().to_vec(),
        HashChoice::Sha384 => SigningKey::<sha2::Sha384>::new(key.clone()).sign(msg).to_bytes().to_vec(),
        HashChoice::Sha512 => SigningKey::<sha2::Sha512>::new(key.clone()).sign(msg).to_bytes().to_vec(),
    }
}

fn digest_parts(hash: HashChoice, parts: &[&[u8]]) -> Vec<u8> {
    macro_rules! run {
        ($d:ty) => {{
            let mut h = <$d>::new();
            for p in parts {
                h.update(p);
            }
            h.finalize().to_vec()
        }};
    }
    match hash {
        HashChoice::Sha1 => run!(sha1::Sha1),
        HashChoice::Sha256 => run!(sha2::Sha256),
        HashChoice::Sha384 => run!(sha2::Sha384),
        HashChoice::Sha512 => run!(sha2::Sha512),
    }
}

fn name() -> Vec<u8> {
    let atv = ber::composite(Tag::SEQUENCE, &[&ber::tlv(Tag::OID, &oid_bytes("2.5.4.3")), &ber::tlv(Tag::UTF8_STRING, b"SPDF Test Issuer")]);
    ber::composite(Tag::SEQUENCE, &[&ber::tlv(Tag::SET, &atv)])
}

fn spki_der(key: &rsa::RsaPrivateKey) -> Vec<u8> {
    let n = key.n().to_bytes_be();
    let e = key.e().to_bytes_be();
    let rsa_key = ber::composite(Tag::SEQUENCE, &[&ber::integer(&n), &ber::integer(&e)]);
    let mut bits = vec![0];
    bits.extend_from_slice(&rsa_key);
    ber::composite(Tag::SEQUENCE, &[&ber::algorithm_identifier(&oid_bytes("1.2.840.113549.1.1.1"), Some(&ber::tlv(Tag::NULL, &[]))), &ber::tlv(Tag::BIT_STRING, &bits)])
}

fn certificate(spki: &[u8], serial: u64) -> Vec<u8> {
    let ski = sha1::Sha1::digest(spki);
    let ext = ber::composite(
        Tag::SEQUENCE,
        &[&ber::tlv(Tag::OID, &oid_bytes("2.5.29.14")), &ber::tlv(Tag::OCTET_STRING, &ber::tlv(Tag::OCTET_STRING, &ski[..20]))],
    );
    let mut tbs = Vec::new();
    tbs.extend_from_slice(&ber::explicit(0, &ber::tlv(Tag::INTEGER, &[2])));
    tbs.extend_from_slice(&ber::integer(&serial.to_be_bytes()));
    let sig_alg = ber::algorithm_identifier(&oid_bytes("1.2.840.113549.1.1.11"), Some(&ber::tlv(Tag::NULL, &[])));
    tbs.extend_from_slice(&sig_alg);
    tbs.extend_from_slice(&name());
    tbs.extend_from_slice(&ber::composite(Tag::SEQUENCE, &[&ber::tlv(Tag::UTC_TIME, b"250101000000Z"), &ber::tlv(Tag::UTC_TIME, b"350101000000Z")]));
    tbs.extend_from_slice(&name());
    tbs.extend_from_slice(spki);
    tbs.extend_from_slice(&ber::explicit(3, &ber::tlv(Tag::SEQUENCE, &ext)));
    let mut cert = ber::tlv(Tag::SEQUENCE, &tbs);
    cert.extend_from_slice(&sig_alg);
    cert.extend_from_slice(&ber::bit_string(&vec![0u8; 256]));
    ber::tlv(Tag::SEQUENCE, &cert)
}

/// Re-encode `tlv` with indefinite lengths on every constructed element.
pub fn indefinite(tlv: &Tlv<'_>, out: &mut Vec<u8>) -> Result<(), ber::BerError> {
    out.push(tlv.tag.0);
    if tlv.tag.is_constructed() {
        out.push(0x80);
        for child in tlv.children() {
            indefinite(&child?, out)?;
        }
        out.extend_from_slice(&[0, 0]);
    } else {
        ber::push_len(out, tlv.content.len());
        out.extend_from_slice(tlv.content);
    }
    Ok(())
}
