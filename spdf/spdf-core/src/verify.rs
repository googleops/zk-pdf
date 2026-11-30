//! The relation `R_SPDF(x; F, η)` (spec §2–§6) and its public values.
//!
//! `verify` derives the signed revision from the issuer's signature (R1–R6), resolves only objects
//! of `S` through its xref chain (X1–X6), evaluates the claim over `Text(S, p)` (§5), applies the
//! optional visibility lint (§6), and returns the public outputs. Bytes after `S` are never read.

use crate::bail;
use crate::claims::{self, Claim, ClaimWitness};
use crate::cms::HashPolicy;
use crate::content;
use crate::doc;
use crate::error::{Code, Error, Result};
use crate::lint::{self, LintPolicy};
use crate::sig::SignatureInfo;
use alloc::string::String;
use alloc::vec::Vec;

/// Which page the claim is about (§2: `page ∈ {public p, hidden}`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum PagePolicy {
    /// 1-based page number, public.
    Public(u32),
    /// The page stays private; the witness supplies it.
    Hidden,
}

/// `policy` (§2).
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Policy {
    pub hash: HashPolicy,
    pub lint: LintPolicy,
    pub page: PagePolicy,
}

impl Default for Policy {
    fn default() -> Self {
        Policy { hash: HashPolicy::Strict, lint: LintPolicy::Strict, page: PagePolicy::Public(1) }
    }
}

/// The public statement `x = (h_pk, φ_desc, policy)`.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Statement {
    /// SHA-256 of the signer's SubjectPublicKeyInfo.
    pub h_pk: [u8; 32],
    pub claim: Claim,
    pub policy: Policy,
    /// Public domain separator mixed into the nullifier (empty by default).
    pub scope: Vec<u8>,
}

/// The witness: the file, the hint, and the private claim parameters.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Witness {
    pub file: Vec<u8>,
    /// Untrusted hint: offset of the signature dictionary object.
    pub sig_offset: u64,
    /// 1-based page for `PagePolicy::Hidden`.
    pub page: u32,
    pub claim: ClaimWitness,
}

/// The public outputs on acceptance (§2).
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Accept {
    /// 0 means accept; a reject never reaches this struct.
    pub result: u16,
    pub h_pk: [u8; 32],
    pub claim: Claim,
    pub policy: Policy,
    pub lint_report: u32,
    /// `SHA-256(signature_value || scope)`.
    pub nullifier: [u8; 32],
    /// The claimed page (present because `PagePolicy::Public` commits it).
    pub page: u32,
}

/// Acceptance plus the private page text (native tooling only; never committed).
pub struct Outcome {
    pub accept: Accept,
    pub text: String,
    /// Number of xref sections traversed (diagnostics).
    pub xref_sections: usize,
}

/// What the guest commits: the acceptance public values, or the reject code (spec §2).
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum GuestOutput {
    Accept(Accept),
    Reject { code: u16 },
}

/// `R_SPDF`. On success the guest commits [`Accept`]; on failure it commits the reject code.
pub fn verify(st: &Statement, w: &Witness) -> Result<Accept> {
    Ok(verify_detailed(st, w)?.accept)
}

pub fn verify_detailed(st: &Statement, w: &Witness) -> Result<Outcome> {
    // R1–R4 over the presented file and the untrusted hint.
    let sig = ct_report!("sig_derive", SignatureInfo::derive(&w.file, w.sig_offset as usize))?;
    // X1–X6 over S.
    let xref = ct_report!("xref_build", sig.build_xref(&w.file))?;
    let mut reader = crate::resolver::Reader::new(sig.signed_revision(&w.file), sig.contents, xref);
    // R6: the dictionary is the AcroForm signature field's /V at exactly the hinted offset.
    ct_report!("reach", sig.check_reachability(&mut reader))?;
    // R5: CMS over M = F[0:b] || F[c:E], bound to h_pk.
    let cms_out = ct_report!("cms", sig.verify_cms(&w.file, &st.h_pk, st.policy.hash))?;
    // §5: page structure and text, resolved only through S.
    let page1 = match st.policy.page {
        PagePolicy::Public(p) => p,
        PagePolicy::Hidden => w.page,
    };
    if page1 == 0 {
        bail!(Code::PageNotFound, "page numbers are 1-based");
    }
    let page = ct_report!("page_load", doc::load_page(&mut reader, page1 - 1))?;
    let content = ct_report!("text", content::extract_page_text(&mut reader, &page))?;
    // §5 claims.
    let m = ct_report!("claim", claims::check(&st.claim, &w.claim, &content.text))?;
    // §6 lint over the operators that produced the match.
    let lint_report = ct_report!("lint", lint::lint(&mut reader, &page, &content, m.start, m.end, st.policy.lint))?;
    if st.policy.lint == LintPolicy::Strict && lint_report & lint::STRICT_BITS != 0 {
        // `lint` already rejects; keep the explicit check so the code path is obvious.
        return Err(Error::new(Code::LintRejected, alloc::format!("lint flags 0x{lint_report:03x}")));
    }
    // §2 nullifier.
    let nullifier = crate::hash::sha256_parts(&[&cms_out.signature_value, &st.scope]);
    Ok(Outcome {
        accept: Accept {
            result: 0,
            h_pk: st.h_pk,
            claim: st.claim.clone(),
            policy: st.policy,
            lint_report,
            nullifier,
            page: page1,
        },
        text: content.text,
        xref_sections: reader.xref_sections(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_policy_is_strict_lint_strict_page_one() {
        let p = Policy::default();
        assert_eq!(p.hash, HashPolicy::Strict);
        assert_eq!(p.lint, LintPolicy::Strict);
        assert_eq!(p.page, PagePolicy::Public(1));
    }

    #[test]
    fn page_zero_and_bad_hints_reject() {
        let st = Statement {
            h_pk: [0u8; 32],
            claim: Claim::Substring { text: b"x".to_vec() },
            policy: Policy { page: PagePolicy::Public(0), ..Policy::default() },
            scope: Vec::new(),
        };
        let w = Witness { file: b"%PDF-1.7".to_vec(), sig_offset: 0, page: 1, claim: ClaimWitness::default() };
        let e = verify(&st, &w).unwrap_err();
        assert_eq!(e.code, Code::SigObjectHeader);
    }
}
