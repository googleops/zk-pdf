//! CMS `SignedData` verification (spec §3 R5).
//!
//! Decodes the DER/BER `SignedData` carried in `/Contents` (trailing zero padding allowed),
//! requires exactly one `SignerInfo` with `signedAttrs` (`contentType = id-data`,
//! `messageDigest = Hash(M)` for `M = F[0:b] || F[c:E]`), verifies the RSA PKCS#1 v1.5
//! signature over `DER(SET OF signedAttrs)` and binds the signer to `h_pk = SHA-256(SPKI)`.
//! The signer certificate is found by the SignerInfo `sid` (issuerAndSerialNumber or
//! subjectKeyIdentifier) among the embedded certificates, whose number is not restricted.

pub mod ber;

#[cfg(any(test, feature = "testkit"))]
pub mod testkit;

use crate::bail;
use crate::error::{Code, Error, Result};
use alloc::vec::Vec;
use ber::{Tag, Tlv};
use rsa::pkcs1v15::Pkcs1v15Sign;
use sha1::Sha1;
use sha2::{Sha256, Sha384, Sha512};

/// `hash_policy` (spec §2, §7.3).
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum HashPolicy {
    /// SHA-256/384/512 only.
    Strict,
    /// Also accept SHA-1 digests (holder-only threat model).
    LegacySha1,
}

/// What R5 hands back to the relation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CmsOutput {
    /// The SignerInfo `signature` value (input of the nullifier).
    pub signature_value: Vec<u8>,
    /// Canonical DER `SubjectPublicKeyInfo` of the signer certificate (preimage of `h_pk`).
    pub spki: Vec<u8>,
}

const fn oid(s: &str) -> ([u8; 32], usize) {
    ber::oid_content(s)
}

const OID_SIGNED_DATA: ([u8; 32], usize) = oid("1.2.840.113549.1.7.2");
const OID_ID_DATA: ([u8; 32], usize) = oid("1.2.840.113549.1.7.1");
const OID_CONTENT_TYPE: ([u8; 32], usize) = oid("1.2.840.113549.1.9.3");
const OID_MESSAGE_DIGEST: ([u8; 32], usize) = oid("1.2.840.113549.1.9.4");
const OID_SHA1: ([u8; 32], usize) = oid("1.3.14.3.2.26");
const OID_SHA224: ([u8; 32], usize) = oid("2.16.840.1.101.3.4.2.4");
const OID_SHA256: ([u8; 32], usize) = oid("2.16.840.1.101.3.4.2.1");
const OID_SHA384: ([u8; 32], usize) = oid("2.16.840.1.101.3.4.2.2");
const OID_SHA512: ([u8; 32], usize) = oid("2.16.840.1.101.3.4.2.3");
const OID_RSA_ENCRYPTION: ([u8; 32], usize) = oid("1.2.840.113549.1.1.1");
const OID_SHA1_WITH_RSA: ([u8; 32], usize) = oid("1.2.840.113549.1.1.5");
const OID_SHA224_WITH_RSA: ([u8; 32], usize) = oid("1.2.840.113549.1.1.14");
const OID_SHA256_WITH_RSA: ([u8; 32], usize) = oid("1.2.840.113549.1.1.11");
const OID_SHA384_WITH_RSA: ([u8; 32], usize) = oid("1.2.840.113549.1.1.12");
const OID_SHA512_WITH_RSA: ([u8; 32], usize) = oid("1.2.840.113549.1.1.13");
const OID_SUBJECT_KEY_IDENTIFIER: ([u8; 32], usize) = oid("2.5.29.14");

fn is_oid(content: &[u8], which: &([u8; 32], usize)) -> bool {
    content == &which.0[..which.1]
}

fn malformed(e: ber::BerError, what: &str) -> Error {
    e.into_error(Code::CmsMalformed, what)
}

fn signer_malformed(e: ber::BerError, what: &str) -> Error {
    e.into_error(Code::CmsSignerInfoMalformed, what)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Hash {
    Sha1,
    Sha256,
    Sha384,
    Sha512,
}

impl Hash {
    fn from_oid(c: &[u8]) -> Option<Hash> {
        if is_oid(c, &OID_SHA1) {
            Some(Hash::Sha1)
        } else if is_oid(c, &OID_SHA256) {
            Some(Hash::Sha256)
        } else if is_oid(c, &OID_SHA384) {
            Some(Hash::Sha384)
        } else if is_oid(c, &OID_SHA512) {
            Some(Hash::Sha512)
        } else {
            None
        }
    }

    fn digest(self, parts: &[&[u8]]) -> Vec<u8> {
        use sha2::Digest;
        match self {
            Hash::Sha1 => {
                let mut h = Sha1::new();
                for p in parts {
                    sha1::Digest::update(&mut h, p);
                }
                h.finalize().to_vec()
            }
            Hash::Sha256 => {
                let mut h = Sha256::new();
                for p in parts {
                    h.update(p);
                }
                h.finalize().to_vec()
            }
            Hash::Sha384 => {
                let mut h = Sha384::new();
                for p in parts {
                    h.update(p);
                }
                h.finalize().to_vec()
            }
            Hash::Sha512 => {
                let mut h = Sha512::new();
                for p in parts {
                    h.update(p);
                }
                h.finalize().to_vec()
            }
        }
    }

    fn scheme(self) -> Pkcs1v15Sign {
        match self {
            Hash::Sha1 => Pkcs1v15Sign::new::<Sha1>(),
            Hash::Sha256 => Pkcs1v15Sign::new::<Sha256>(),
            Hash::Sha384 => Pkcs1v15Sign::new::<Sha384>(),
            Hash::Sha512 => Pkcs1v15Sign::new::<Sha512>(),
        }
    }

    /// The same scheme with the RFC 4055 variant of `DigestInfo` (no `NULL` parameters), which
    /// some signers emit. Both variants carry the digest OID, so both bind the same algorithm.
    fn scheme_no_null(self) -> Pkcs1v15Sign {
        let (oid, digest_len): (&[u8], usize) = match self {
            Hash::Sha1 => (&OID_SHA1.0[..OID_SHA1.1], 20),
            Hash::Sha256 => (&OID_SHA256.0[..OID_SHA256.1], 32),
            Hash::Sha384 => (&OID_SHA384.0[..OID_SHA384.1], 48),
            Hash::Sha512 => (&OID_SHA512.0[..OID_SHA512.1], 64),
        };
        let n = oid.len() as u8;
        let mut prefix = alloc::vec![0x30, n + 6 + digest_len as u8, 0x30, n + 2, 0x06, n];
        prefix.extend_from_slice(oid);
        prefix.extend_from_slice(&[0x04, digest_len as u8]);
        Pkcs1v15Sign { hash_len: Some(digest_len), prefix: prefix.into_boxed_slice() }
    }
}

/// Verify the CMS in `cms` (trailing zero padding allowed) against `message_parts`, the
/// consecutive byte slices of `M`, under `h_pk = SHA-256(SPKI)`.
pub fn verify_signed_data(cms: &[u8], message_parts: &[&[u8]], h_pk: &[u8; 32], policy: HashPolicy) -> Result<CmsOutput> {
    let out = verify_structure(cms, message_parts, policy)?;
    if crate::hash::sha256(&out.spki) != *h_pk {
        bail!(Code::SignerKeyMismatch, "SHA-256(SPKI) of the signer certificate is not h_pk");
    }
    Ok(out)
}

/// R5 without the `h_pk` binding: structure, `signedAttrs`, `messageDigest`, signer certificate
/// and RSA signature. The caller applies `SHA-256(SPKI) = h_pk`. Split out for tests and the hint
/// tooling (the binding is a single extra check, never a weaker verification path).
pub fn verify_structure(cms: &[u8], message_parts: &[&[u8]], policy: HashPolicy) -> Result<CmsOutput> {
    let mut top = ber::Reader::new(cms);
    let info = top.next().map_err(|e| malformed(e, "ContentInfo"))?;
    let info = info.with_tag(Tag::SEQUENCE).map_err(|e| malformed(e, "ContentInfo"))?;
    let mut fields = info.children();
    let content_type = fields.expect(Tag::OID).map_err(|e| malformed(e, "ContentInfo.contentType"))?;
    if !is_oid(content_type.oid().map_err(|e| malformed(e, "ContentInfo.contentType"))?, &OID_SIGNED_DATA) {
        bail!(Code::CmsNotSignedData, "the ContentInfo is not id-signedData");
    }
    let content = fields.expect(Tag::context(0, true)).map_err(|e| malformed(e, "ContentInfo.content"))?;
    fields.expect_end().map_err(|e| malformed(e, "ContentInfo"))?;
    if top.rest().iter().any(|&b| b != 0) {
        bail!(Code::CmsMalformed, "{} trailing bytes after the ContentInfo", top.rest().len());
    }

    // SignedData ::= SEQUENCE { version, digestAlgorithms, encapContentInfo,
    //                           certificates [0] IMPLICIT OPTIONAL, crls [1] IMPLICIT OPTIONAL,
    //                           signerInfos SET OF SignerInfo }
    let signed_data = content.children().expect(Tag::SEQUENCE).map_err(|e| malformed(e, "SignedData"))?;
    let mut sd = signed_data.children();
    sd.expect(Tag::INTEGER).map_err(|e| malformed(e, "SignedData.version"))?;
    sd.expect(Tag::SET).map_err(|e| malformed(e, "SignedData.digestAlgorithms"))?;
    let encap = sd.expect(Tag::SEQUENCE).map_err(|e| malformed(e, "SignedData.encapContentInfo"))?;
    let mut ec = encap.children();
    let econtent_type = ec.expect(Tag::OID).map_err(|e| malformed(e, "encapContentInfo.eContentType"))?;
    if !is_oid(econtent_type.oid().map_err(|e| malformed(e, "encapContentInfo.eContentType"))?, &OID_ID_DATA) {
        bail!(Code::CmsMalformed, "encapContentInfo.eContentType is not id-data");
    }
    // `eContent [0] EXPLICIT OCTET STRING OPTIONAL`: absent for a detached signature
    // (adbe.pkcs7.detached / ETSI.CAdES.detached), present for `adbe.pkcs7.sha1`, where the
    // content is SHA-1(M) and the signed attributes cover that digest (ISO 32000-2 12.8.3.3.2).
    let econtent: Option<Vec<u8>> = match ec.next_opt().map_err(|e| malformed(e, "encapContentInfo"))? {
        None => None,
        Some(ec) => {
            let inner = ec.children().expect(Tag::OCTET_STRING).map_err(|e| malformed(e, "encapContentInfo.eContent"))?;
            Some(inner.content.to_vec())
        }
    };
    ec.expect_end().map_err(|e| malformed(e, "encapContentInfo"))?;
    let mut certificates: Vec<Tlv<'_>> = Vec::new();
    if let Some(certs) = sd.expect_opt(Tag::context(0, true)).map_err(|e| malformed(e, "SignedData.certificates"))? {
        for cert in certs.children() {
            let cert = cert.map_err(|e| malformed(e, "SignedData.certificates"))?;
            if cert.tag == Tag::SEQUENCE {
                certificates.push(cert); // attribute certificates (tag [0] or [2]) are skipped
            }
        }
        if certificates.len() > 64 {
            bail!(Code::LimitExceeded, "more than 64 embedded certificates");
        }
    }
    sd.expect_opt(Tag::context(1, true)).map_err(|e| malformed(e, "SignedData.crls"))?;
    let signer_infos = sd.expect(Tag::SET).map_err(|e| malformed(e, "SignedData.signerInfos"))?;
    let signer_infos: Vec<Tlv<'_>> = signer_infos.children().into_iter().collect::<core::result::Result<_, _>>().map_err(|e| malformed(e, "SignedData.signerInfos"))?;
    sd.expect_end().map_err(|e| malformed(e, "SignedData"))?;
    if signer_infos.len() != 1 {
        bail!(Code::CmsSignerCount, "{} SignerInfo structures, exactly one is required", signer_infos.len());
    }
    let signer = signer_infos[0].with_tag(Tag::SEQUENCE).map_err(|e| signer_malformed(e, "SignerInfo"))?;

    // SignerInfo ::= SEQUENCE { version, sid, digestAlgorithm, signedAttrs [0] IMPLICIT OPTIONAL,
    //                           signatureAlgorithm, signature, unsignedAttrs [1] IMPLICIT OPTIONAL }
    let mut si = signer.children();
    si.expect(Tag::INTEGER).map_err(|e| signer_malformed(e, "SignerInfo.version"))?;
    let sid = si.next().map_err(|e| signer_malformed(e, "SignerInfo.sid"))?;
    let sid = match sid.tag {
        Tag::SEQUENCE => {
            let mut s = sid.children();
            let issuer = s.expect(Tag::SEQUENCE).map_err(|e| signer_malformed(e, "issuerAndSerialNumber.issuer"))?;
            let serial = s.expect(Tag::INTEGER).map_err(|e| signer_malformed(e, "issuerAndSerialNumber.serialNumber"))?;
            s.expect_end().map_err(|e| signer_malformed(e, "issuerAndSerialNumber"))?;
            let issuer = ber::canonical(&issuer).map_err(|e| signer_malformed(e, "issuerAndSerialNumber.issuer"))?;
            Sid::IssuerAndSerial { issuer, serial: trim_leading_zeros(serial.uint_bytes().map_err(|e| signer_malformed(e, "issuerAndSerialNumber.serialNumber"))?) }
        }
        t if t == Tag::context(0, false) => Sid::SubjectKeyIdentifier(sid.content),
        _ => bail!(Code::CmsSignerInfoMalformed, "SignerInfo.sid is neither issuerAndSerialNumber nor subjectKeyIdentifier"),
    };
    let digest_alg = si.expect(Tag::SEQUENCE).map_err(|e| signer_malformed(e, "SignerInfo.digestAlgorithm"))?;
    let (digest_oid, digest_params) = algorithm(&digest_alg).map_err(|e| signer_malformed(e, "SignerInfo.digestAlgorithm"))?;
    let hash = Hash::from_oid(digest_oid)
        .ok_or_else(|| Error::new(Code::DigestAlgUnsupported, "digest algorithm is not one of SHA-1/256/384/512"))?;
    if hash == Hash::Sha1 && policy == HashPolicy::Strict {
        bail!(Code::DigestAlgUnsupported, "SHA-1 is not allowed under hash_policy = strict");
    }
    let signed_attrs = si.expect_opt(Tag::context(0, true)).map_err(|e| signer_malformed(e, "SignerInfo.signedAttrs"))?;
    let sig_alg = si.expect(Tag::SEQUENCE).map_err(|e| signer_malformed(e, "SignerInfo.signatureAlgorithm"))?;
    let (sig_oid, sig_params) = algorithm(&sig_alg).map_err(|e| signer_malformed(e, "SignerInfo.signatureAlgorithm"))?;
    let signature = si.expect(Tag::OCTET_STRING).map_err(|e| signer_malformed(e, "SignerInfo.signature"))?;
    si.expect_opt(Tag::context(1, true)).map_err(|e| signer_malformed(e, "SignerInfo.unsignedAttrs"))?;
    si.expect_end().map_err(|e| signer_malformed(e, "SignerInfo"))?;

    let rsa_with = is_oid(sig_oid, &OID_RSA_ENCRYPTION)
        || is_oid(sig_oid, &OID_SHA1_WITH_RSA) && hash == Hash::Sha1
        || is_oid(sig_oid, &OID_SHA256_WITH_RSA) && hash == Hash::Sha256
        || is_oid(sig_oid, &OID_SHA384_WITH_RSA) && hash == Hash::Sha384
        || is_oid(sig_oid, &OID_SHA512_WITH_RSA) && hash == Hash::Sha512;
    if !rsa_with {
        bail!(Code::SignatureAlgUnsupported, "signatureAlgorithm is not RSA PKCS#1 v1.5 with the SignerInfo digest");
    }
    // Parameters of both AlgorithmIdentifiers: absent or NULL only (RSA-PSS carries its own).
    for (params, what) in [(digest_params, "digestAlgorithm"), (sig_params, "signatureAlgorithm")] {
        if let Some(p) = params {
            if p.tag != Tag::NULL {
                bail!(Code::SignatureAlgUnsupported, "{what} has parameters other than NULL (e.g. RSA-PSS)");
            }
        }
    }

    // R5 has two forms. (1) `signedAttrs` present: `messageDigest` covers M (detached) or the
    // encapsulated SHA-1(M) (`adbe.pkcs7.sha1`), and the RSA signature covers
    // DER(SET OF signedAttrs). (2) `signedAttrs` absent: only accepted when the signature is
    // over encapsulated content that equals SHA-1(M) — real `adbe.pkcs7.sha1` writers emit this
    // form. Both forms bind M; `hash_policy = strict` rejects the SHA-1 content binding.
    let mut der_signed_attrs: Option<Vec<u8>> = None;
    let mut direct_content: Option<Vec<u8>> = None;
    match signed_attrs {
        Some(signed_attrs) => {
            // Attribute ::= SEQUENCE { attrType OID, attrValues SET OF ATTRIBUTE_VALUE }
            let mut attrs: Vec<Vec<u8>> = Vec::new();
            let mut content_type_attr: Option<&[u8]> = None;
            let mut message_digest_attr: Option<&[u8]> = None;
            for attr in signed_attrs.children() {
                let attr = attr.map_err(|e| signer_malformed(e, "SignerInfo.signedAttrs"))?;
                let attr = attr.with_tag(Tag::SEQUENCE).map_err(|e| signer_malformed(e, "signedAttrs entry"))?;
                let mut a = attr.children();
                let ty = a.expect(Tag::OID).map_err(|e| signer_malformed(e, "Attribute.attrType"))?;
                let ty = ty.oid().map_err(|e| signer_malformed(e, "Attribute.attrType"))?;
                let values = a.expect(Tag::SET).map_err(|e| signer_malformed(e, "Attribute.attrValues"))?;
                let values: Vec<Tlv<'_>> = values.children().into_iter().collect::<core::result::Result<_, _>>().map_err(|e| signer_malformed(e, "Attribute.attrValues"))?;
                a.expect_end().map_err(|e| signer_malformed(e, "Attribute"))?;
                if values.len() != 1 {
                    bail!(Code::CmsSignerInfoMalformed, "signed attribute has {} values, exactly one is required", values.len());
                }
                if is_oid(ty, &OID_CONTENT_TYPE) {
                    if content_type_attr.is_some() {
                        bail!(Code::CmsSignerInfoMalformed, "duplicate contentType signed attribute");
                    }
                    content_type_attr = Some(values[0].oid().map_err(|e| signer_malformed(e, "contentType attribute"))?);
                } else if is_oid(ty, &OID_MESSAGE_DIGEST) {
                    if message_digest_attr.is_some() {
                        bail!(Code::CmsSignerInfoMalformed, "duplicate messageDigest signed attribute");
                    }
                    let v = values[0].with_tag(Tag::OCTET_STRING).map_err(|e| signer_malformed(e, "messageDigest attribute"))?;
                    message_digest_attr = Some(v.content);
                }
                attrs.push(ber::canonical(&attr).map_err(|e| signer_malformed(e, "signedAttrs entry"))?);
                if attrs.len() > 256 {
                    bail!(Code::LimitExceeded, "more than 256 signed attributes");
                }
            }
            match content_type_attr {
                None => bail!(Code::CmsSignedAttrsIncomplete, "signedAttrs has no contentType attribute"),
                Some(c) if !is_oid(c, &OID_ID_DATA) => bail!(Code::CmsSignedAttrsIncomplete, "signedAttrs contentType is not id-data"),
                Some(_) => {}
            }
            let Some(message_digest) = message_digest_attr else {
                bail!(Code::CmsSignedAttrsIncomplete, "signedAttrs has no messageDigest attribute");
            };
            // The digest that `messageDigest` covers: M itself for a detached signature, or the
            // encapsulated SHA-1(M) for `adbe.pkcs7.sha1`; then either CMS convention is accepted
            // (messageDigest over eContent or over M), since both bind M.
            let digest_ok = if let Some(c) = &econtent {
                if policy == HashPolicy::Strict {
                    bail!(Code::DigestAlgUnsupported, "an adbe.pkcs7.sha1 content digest (SHA-1) is not allowed under strict");
                }
                if ct_report!("cms_digest", crate::hash::sha1_parts(message_parts)).as_slice() != c.as_slice() {
                    bail!(Code::DigestMismatch, "the encapsulated content is not SHA-1(M)");
                }
                hash.digest(&[c.as_slice()]) == message_digest || ct_report!("cms_digest", hash.digest(message_parts)) == message_digest
            } else {
                ct_report!("cms_digest", hash.digest(message_parts)) == message_digest
            };
            if !digest_ok {
                bail!(Code::DigestMismatch, "messageDigest is not Hash(M) under the SignerInfo digest algorithm");
            }
            der_signed_attrs = Some(ber::set_of(attrs));
        }
        None => {
            let Some(c) = econtent.clone() else {
                bail!(Code::CmsNoSignedAttrs, "the SignerInfo has no signedAttrs and no encapsulated content");
            };
            if policy == HashPolicy::Strict {
                bail!(Code::DigestAlgUnsupported, "an adbe.pkcs7.sha1 content digest (SHA-1) is not allowed under strict");
            }
            if ct_report!("cms_digest", crate::hash::sha1_parts(message_parts)).as_slice() != c.as_slice() {
                bail!(Code::DigestMismatch, "the encapsulated content is not SHA-1(M)");
            }
            direct_content = Some(c);
        }
    }

    // Signer certificate and key.
    let mut candidates: Vec<(Vec<u8>, rsa::RsaPublicKey)> = Vec::new();
    for cert in &certificates {
        let parsed = parse_certificate(cert).map_err(|e| signer_malformed(e, "embedded certificate"))?;
        if !sid.matches(&parsed) {
            continue;
        }
        if candidates.len() == 8 {
            break;
        }
        candidates.push((parsed.spki, parsed.key));
    }
    if candidates.is_empty() {
        bail!(Code::CmsSignerCertNotFound, "no embedded certificate matches the SignerInfo sid");
    }
    let signed_digest = match (&der_signed_attrs, &direct_content) {
        (Some(attrs), _) => hash.digest(&[attrs.as_slice()]),
        (None, Some(c)) => hash.digest(&[c.as_slice()]),
        _ => bail!(Code::CmsNoSignedAttrs, "the SignerInfo has neither signedAttrs nor accepted encapsulated content"),
    };
    for (spki, key) in &candidates {
        let first = ct_report!("cms_rsa", key.verify(hash.scheme(), &signed_digest, signature.content));
        if first.is_ok() || ct_report!("cms_rsa", key.verify(hash.scheme_no_null(), &signed_digest, signature.content)).is_ok() {
            return Ok(CmsOutput { signature_value: signature.content.to_vec(), spki: spki.clone() });
        }
    }
    bail!(Code::SignatureInvalid, "no candidate certificate key verifies the RSA signature over the signed bytes");
}

/// DER `SubjectPublicKeyInfo` of an X.509 certificate (used by `spdf keyhash`).
pub fn certificate_spki(cert_der: &[u8]) -> Result<Vec<u8>> {
    let tlv = ber::Reader::new(cert_der)
        .next()
        .map_err(|e| malformed(e, "certificate"))?
        .with_tag(Tag::SEQUENCE)
        .map_err(|e| malformed(e, "certificate"))?;
    Ok(parse_certificate(&tlv).map_err(|e| malformed(e, "certificate"))?.spki)
}

fn trim_leading_zeros(b: &[u8]) -> &[u8] {
    let i = b.iter().position(|&x| x != 0).unwrap_or(b.len());
    &b[i..]
}

/// `(OID, parameters)` of an AlgorithmIdentifier; the parameters are absent, NULL, or anything
/// else that the caller decides about.
fn algorithm<'a>(ai: &Tlv<'a>) -> core::result::Result<(&'a [u8], Option<Tlv<'a>>), ber::BerError> {
    let mut c = ai.children();
    let o = c.expect(Tag::OID)?;
    let params = c.next_opt()?;
    c.expect_end()?;
    Ok((o.oid()?, params))
}

enum Sid<'a> {
    IssuerAndSerial { issuer: Vec<u8>, serial: &'a [u8] },
    SubjectKeyIdentifier(&'a [u8]),
}

impl Sid<'_> {
    fn matches(&self, cert: &ParsedCertificate) -> bool {
        match self {
            Sid::IssuerAndSerial { issuer, serial } => cert.issuer == *issuer && trim_leading_zeros(&cert.serial) == *serial,
            Sid::SubjectKeyIdentifier(ski) => cert.ski.as_deref() == Some(*ski),
        }
    }
}

struct ParsedCertificate {
    issuer: Vec<u8>,
    serial: Vec<u8>,
    ski: Option<Vec<u8>>,
    /// Canonical DER of subjectPublicKeyInfo.
    spki: Vec<u8>,
    key: rsa::RsaPublicKey,
}

/// Parse an X.509 certificate only as far as R5 needs it.
fn parse_certificate(cert: &Tlv<'_>) -> core::result::Result<ParsedCertificate, ber::BerError> {
    let mut c = cert.children();
    let tbs = c.expect(Tag::SEQUENCE)?;
    c.expect(Tag::SEQUENCE)?;
    c.expect(Tag::BIT_STRING)?;
    c.expect_end()?;
    let mut t = tbs.children();
    if let Some(version) = t.expect_opt(Tag::context(0, true))? {
        // Version ::= INTEGER is wrapped in `[0] EXPLICIT`.
        let mut v = version.children();
        v.expect(Tag::INTEGER)?;
        v.expect_end()?;
    }
    let serial = t.expect(Tag::INTEGER)?.uint_bytes()?.to_vec();
    t.expect(Tag::SEQUENCE)?; // signature
    let issuer = ber::canonical(&t.expect(Tag::SEQUENCE)?)?;
    t.expect(Tag::SEQUENCE)?; // validity
    t.expect(Tag::SEQUENCE)?; // subject
    let spki_tlv = t.expect(Tag::SEQUENCE)?;
    let spki = ber::canonical(&spki_tlv)?;
    let mut ski = None;
    while let Some(next) = t.next_opt()? {
        if next.tag == Tag::context(3, true) {
            let mut exts = next.children().expect(Tag::SEQUENCE)?.children();
            while let Some(ext) = exts.next_opt()? {
                let ext = ext.with_tag(Tag::SEQUENCE)?;
                let mut e = ext.children();
                let ty = e.expect(Tag::OID)?;
                let critical = e.next_opt()?;
                let value = match critical {
                    Some(v) if v.tag == Tag::BOOLEAN => e.expect(Tag::OCTET_STRING)?,
                    Some(v) => v.with_tag(Tag::OCTET_STRING)?,
                    None => return Err(ber::BerError { kind: ber::BerKind::Truncated, offset: ext.start }),
                };
                if is_oid(ty.oid()?, &OID_SUBJECT_KEY_IDENTIFIER) {
                    let inner = ber::Reader::new(value.content).expect(Tag::OCTET_STRING)?;
                    ski = Some(inner.content.to_vec());
                }
                e.expect_end()?;
            }
        }
    }
    // subjectPublicKeyInfo ::= SEQUENCE { algorithm AlgorithmIdentifier, subjectPublicKey BIT STRING }
    let mut s = spki_tlv.children();
    let alg = s.expect(Tag::SEQUENCE)?;
    let alg_oid = algorithm(&alg)?.0;
    let bit_string = s.expect(Tag::BIT_STRING)?;
    s.expect_end()?;
    if !is_oid(alg_oid, &OID_RSA_ENCRYPTION) || bit_string.content.first() != Some(&0) {
        return Err(ber::BerError { kind: ber::BerKind::UnexpectedTag { expected: Tag::SEQUENCE, found: None }, offset: spki_tlv.start });
    }
    let rsa_key = ber::Reader::new(&bit_string.content[1..]).expect(Tag::SEQUENCE)?;
    let mut k = rsa_key.children();
    let n = k.expect(Tag::INTEGER)?.uint_bytes()?;
    let e = k.expect(Tag::INTEGER)?.uint_bytes()?;
    k.expect_end()?;
    let key = rsa::RsaPublicKey::new(rsa::BigUint::from_bytes_be(n), rsa::BigUint::from_bytes_be(e))
        .map_err(|_| ber::BerError { kind: ber::BerKind::BadValue("RSAPublicKey"), offset: rsa_key.start })?;
    Ok(ParsedCertificate { issuer, serial, ski, spki, key })
}

#[cfg(test)]
mod tests;
