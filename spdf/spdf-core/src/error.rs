//! Typed reject codes.
//!
//! Spec §8: "Every reject is a typed error code, so usability and soundness tables can be
//! built from them." The numeric values are stable: the guest commits the `u16` code as its
//! `result` public value, so native and guest verdicts compare bit for bit.

use alloc::string::String;
use core::fmt;

/// Every way an SPDF verification can fail. Grouped by the spec rule that produces it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
#[repr(u16)]
pub enum Code {
    // ---- R1: signature dictionary --------------------------------............................
    /// `o_sig` does not start with `n g obj`.
    SigObjectHeader = 100,
    /// The object at `o_sig` is not a dictionary.
    SigObjectNotDict = 101,
    /// No `/Type /Sig`, and not (`/Filter` + a supported `/SubFilter`); or `/SubFilter` unsupported.
    SigDictTypeUnsupported = 102,
    /// The signature dictionary has a duplicate key (ambiguous or decoy `/ByteRange`, `/Contents`).
    SigDictDuplicateKey = 103,
    /// No `/ByteRange`.
    ByteRangeMissing = 104,
    /// `/ByteRange` is not a direct array of exactly four non-negative integers.
    ByteRangeMalformed = 105,
    /// No `/Contents`.
    ContentsMissing = 106,
    /// `/Contents` is not a hex string.
    ContentsNotHex = 107,
    // ---- R2: range shape ---------------------------------------------------------------
    /// `a0 != 0`, `!(0 < b < c)`, `c + d > |F|`, or `F[b:c]` is not exactly the `/Contents` hex.
    ByteRangeShape = 110,
    // ---- R3: dictionary inside the signed bytes ------------------------------------------
    /// The signature dictionary object is not inside `[0,b) U [c,E)` outside the gap.
    SigDictInGap = 120,
    // ---- R4: revision end ----------------------------------------------------------------
    /// `S` does not end with `%%EOF` (+ <= 2 EOL), or the final `startxref` trailer is malformed.
    RevisionEndMalformed = 130,
    // ---- R5: CMS -------------------------------------------------------------------------
    /// DER/BER decoding failure or an unexpected CMS structure.
    CmsMalformed = 140,
    /// The ContentInfo is not `id-signedData`.
    CmsNotSignedData = 141,
    /// Not exactly one SignerInfo.
    CmsSignerCount = 142,
    /// A SignerInfo field is missing or malformed (sid, digestAlgorithm, signatureAlgorithm, ...).
    CmsSignerInfoMalformed = 143,
    /// `signedAttrs` is absent.
    CmsNoSignedAttrs = 144,
    /// `signedAttrs` lacks `contentType = id-data` or `messageDigest`.
    CmsSignedAttrsIncomplete = 145,
    /// The SignerInfo `sid` matches none of the embedded certificates.
    CmsSignerCertNotFound = 146,
    /// Digest algorithm not allowed by `hash_policy` (e.g. SHA-1 under `strict`).
    DigestAlgUnsupported = 147,
    /// Signature algorithm is not RSA PKCS#1 v1.5 (e.g. RSA-PSS, ECDSA).
    SignatureAlgUnsupported = 148,
    /// `messageDigest != Hash(F[0:b] || F[c:E])`.
    DigestMismatch = 149,
    /// The RSA signature over `DER(SET OF signedAttrs)` does not verify.
    SignatureInvalid = 150,
    /// `SHA-256(SPKI(pk)) != h_pk`.
    SignerKeyMismatch = 151,
    // ---- R6: structural reachability -----------------------------------------------------
    /// No field with `/FT /Sig` reachable from `Catalog /AcroForm /Fields` has `/V` = the signature object.
    SigFieldUnreachable = 160,
    /// The signature object is reachable but the xref locates it at a different offset than `o_sig`.
    SigObjectNotAtHint = 161,
    // ---- X1-X6: strict object resolution --------------------------------------------------
    /// A classic table or xref stream is malformed.
    XrefSectionMalformed = 200,
    /// More than 64 xref sections in the chain.
    XrefTooManySections = 201,
    /// `/Prev` does not point strictly earlier inside `S`.
    XrefPrevNotEarlier = 202,
    /// `/Encrypt` in a trailer of `S`.
    DocumentEncrypted = 210,
    /// An xref entry or stream lies at an offset `>= E` (outside the signed revision).
    ObjectOutsideRevision = 211,
    /// No xref section has an entry for the object.
    ObjectMissing = 212,
    /// The newest xref entry for the object is free (type 0).
    ObjectFree = 213,
    /// `X3`: the object at the offset is not `n g obj` with the referenced `n` and `g`.
    ObjectHeaderMismatch = 214,
    /// The object body, `endstream` or `endobj` is malformed.
    ObjectMalformed = 215,
    /// An object stream is itself stored in an object stream.
    ObjectStreamNested = 216,
    /// ObjStm header/`N`/`First` malformed, or an entry's object number differs from `n`.
    ObjectStreamMalformed = 217,
    /// `X5`: the object resolves differently under the classic-only and the PDF >= 1.5 view.
    HybridConflict = 218,
    /// Stream data would cross `E` or enter `[b, c)`.
    StreamOutsideRevision = 219,
    /// A stream filter is not in the supported set.
    UnsupportedFilter = 220,
    /// A supported filter failed to decode its data.
    FilterDecodeFailed = 221,
    /// A dictionary has a duplicate key.
    DictDuplicateKey = 222,
    /// Recursion over the limits (`/Length` chain, reference chain, page tree, AcroForm depth).
    DepthExceeded = 230,
    /// A resource limit was hit (decompressed size, token count, text length).
    LimitExceeded = 231,
    // ---- document structure --------------------------------------------------------------
    CatalogMissing = 300,
    CatalogMalformed = 301,
    PageTreeMalformed = 302,
    PageNotFound = 303,
    PageResourcesMissing = 304,
    PageContentsMissing = 305,
    // ---- text ----------------------------------------------------------------------------
    /// A font dictionary is malformed.
    FontMalformed = 400,
    /// A font type/encoding is outside the supported subset.
    FontUnsupported = 401,
    /// A `/ToUnicode` CMap could not be parsed.
    ToUnicodeMalformed = 402,
    /// Text is shown with a font that has no usable Unicode mapping.
    UnmappableText = 403,
    /// A content stream could not be tokenised/interpreted.
    ContentStreamMalformed = 404,
    // ---- claims --------------------------------------------------------------------------
    /// `C-substring`: `T` does not occur in `Text(S, p)`.
    ClaimMismatch = 500,
    /// `C-field`: the anchor occurs, but no following token matches the decimal/date grammar.
    FieldValueMissing = 501,
    /// `C-field`: a value follows the anchor, but `op(value, t)` does not hold.
    FieldPredicateFalse = 502,
    // ---- lint ----------------------------------------------------------------------------
    /// `lint = strict` and one of V1-V7 fired for the matched text operators.
    LintRejected = 600,
    // ---- statement / input ---------------------------------------------------------------
    /// The statement or witness is not well formed (bad claim encoding, hidden-text hash mismatch, ...).
    MalformedInput = 900,
}

impl Code {
    /// The code with this numeric id, e.g. from a guest's committed reject code.
    pub const fn from_id(id: u16) -> Option<Code> {
        Some(match id {
            100 => Code::SigObjectHeader,
            101 => Code::SigObjectNotDict,
            102 => Code::SigDictTypeUnsupported,
            103 => Code::SigDictDuplicateKey,
            104 => Code::ByteRangeMissing,
            105 => Code::ByteRangeMalformed,
            106 => Code::ContentsMissing,
            107 => Code::ContentsNotHex,
            110 => Code::ByteRangeShape,
            120 => Code::SigDictInGap,
            130 => Code::RevisionEndMalformed,
            140 => Code::CmsMalformed,
            141 => Code::CmsNotSignedData,
            142 => Code::CmsSignerCount,
            143 => Code::CmsSignerInfoMalformed,
            144 => Code::CmsNoSignedAttrs,
            145 => Code::CmsSignedAttrsIncomplete,
            146 => Code::CmsSignerCertNotFound,
            147 => Code::DigestAlgUnsupported,
            148 => Code::SignatureAlgUnsupported,
            149 => Code::DigestMismatch,
            150 => Code::SignatureInvalid,
            151 => Code::SignerKeyMismatch,
            160 => Code::SigFieldUnreachable,
            161 => Code::SigObjectNotAtHint,
            200 => Code::XrefSectionMalformed,
            201 => Code::XrefTooManySections,
            202 => Code::XrefPrevNotEarlier,
            210 => Code::DocumentEncrypted,
            211 => Code::ObjectOutsideRevision,
            212 => Code::ObjectMissing,
            213 => Code::ObjectFree,
            214 => Code::ObjectHeaderMismatch,
            215 => Code::ObjectMalformed,
            216 => Code::ObjectStreamNested,
            217 => Code::ObjectStreamMalformed,
            218 => Code::HybridConflict,
            219 => Code::StreamOutsideRevision,
            220 => Code::UnsupportedFilter,
            221 => Code::FilterDecodeFailed,
            222 => Code::DictDuplicateKey,
            230 => Code::DepthExceeded,
            231 => Code::LimitExceeded,
            300 => Code::CatalogMissing,
            301 => Code::CatalogMalformed,
            302 => Code::PageTreeMalformed,
            303 => Code::PageNotFound,
            304 => Code::PageResourcesMissing,
            305 => Code::PageContentsMissing,
            400 => Code::FontMalformed,
            401 => Code::FontUnsupported,
            402 => Code::ToUnicodeMalformed,
            403 => Code::UnmappableText,
            404 => Code::ContentStreamMalformed,
            500 => Code::ClaimMismatch,
            501 => Code::FieldValueMissing,
            502 => Code::FieldPredicateFalse,
            600 => Code::LintRejected,
            900 => Code::MalformedInput,
            _ => return None,
        })
    }
}

impl Code {
    /// Stable numeric code (committed by the guest as `result`; 0 means accept).
    #[inline]
    pub const fn id(self) -> u16 {
        self as u16
    }

    /// Stable snake_case name used in the reject-code histograms.
    pub const fn name(self) -> &'static str {
        match self {
            Code::SigObjectHeader => "sig_object_header",
            Code::SigObjectNotDict => "sig_object_not_dict",
            Code::SigDictTypeUnsupported => "sig_dict_type_unsupported",
            Code::SigDictDuplicateKey => "sig_dict_duplicate_key",
            Code::ByteRangeMissing => "byte_range_missing",
            Code::ByteRangeMalformed => "byte_range_malformed",
            Code::ContentsMissing => "contents_missing",
            Code::ContentsNotHex => "contents_not_hex",
            Code::ByteRangeShape => "byte_range_shape",
            Code::SigDictInGap => "sig_dict_in_gap",
            Code::RevisionEndMalformed => "revision_end_malformed",
            Code::CmsMalformed => "cms_malformed",
            Code::CmsNotSignedData => "cms_not_signed_data",
            Code::CmsSignerCount => "cms_signer_count",
            Code::CmsSignerInfoMalformed => "cms_signer_info_malformed",
            Code::CmsNoSignedAttrs => "cms_no_signed_attrs",
            Code::CmsSignedAttrsIncomplete => "cms_signed_attrs_incomplete",
            Code::CmsSignerCertNotFound => "cms_signer_cert_not_found",
            Code::DigestAlgUnsupported => "digest_alg_unsupported",
            Code::SignatureAlgUnsupported => "signature_alg_unsupported",
            Code::DigestMismatch => "digest_mismatch",
            Code::SignatureInvalid => "signature_invalid",
            Code::SignerKeyMismatch => "signer_key_mismatch",
            Code::SigFieldUnreachable => "sig_field_unreachable",
            Code::SigObjectNotAtHint => "sig_object_not_at_hint",
            Code::XrefSectionMalformed => "xref_section_malformed",
            Code::XrefTooManySections => "xref_too_many_sections",
            Code::XrefPrevNotEarlier => "xref_prev_not_earlier",
            Code::DocumentEncrypted => "document_encrypted",
            Code::ObjectOutsideRevision => "object_outside_revision",
            Code::ObjectMissing => "object_missing",
            Code::ObjectFree => "object_free",
            Code::ObjectHeaderMismatch => "object_header_mismatch",
            Code::ObjectMalformed => "object_malformed",
            Code::ObjectStreamNested => "object_stream_nested",
            Code::ObjectStreamMalformed => "object_stream_malformed",
            Code::HybridConflict => "hybrid_conflict",
            Code::StreamOutsideRevision => "stream_outside_revision",
            Code::UnsupportedFilter => "unsupported_filter",
            Code::FilterDecodeFailed => "filter_decode_failed",
            Code::DictDuplicateKey => "dict_duplicate_key",
            Code::DepthExceeded => "depth_exceeded",
            Code::LimitExceeded => "limit_exceeded",
            Code::CatalogMissing => "catalog_missing",
            Code::CatalogMalformed => "catalog_malformed",
            Code::PageTreeMalformed => "page_tree_malformed",
            Code::PageNotFound => "page_not_found",
            Code::PageResourcesMissing => "page_resources_missing",
            Code::PageContentsMissing => "page_contents_missing",
            Code::FontMalformed => "font_malformed",
            Code::FontUnsupported => "font_unsupported",
            Code::ToUnicodeMalformed => "tounicode_malformed",
            Code::UnmappableText => "unmappable_text",
            Code::ContentStreamMalformed => "content_stream_malformed",
            Code::ClaimMismatch => "claim_mismatch",
            Code::FieldValueMissing => "field_value_missing",
            Code::FieldPredicateFalse => "field_predicate_false",
            Code::LintRejected => "lint_rejected",
            Code::MalformedInput => "malformed_input",
        }
    }

    /// Spec section that defines the rule (for the report's tables).
    pub const fn rule(self) -> &'static str {
        match self {
            Code::SigObjectHeader
            | Code::SigObjectNotDict
            | Code::SigDictTypeUnsupported
            | Code::SigDictDuplicateKey
            | Code::ByteRangeMissing
            | Code::ByteRangeMalformed
            | Code::ContentsMissing
            | Code::ContentsNotHex => "R1",
            Code::ByteRangeShape => "R2",
            Code::SigDictInGap => "R3",
            Code::RevisionEndMalformed => "R4",
            Code::CmsMalformed
            | Code::CmsNotSignedData
            | Code::CmsSignerCount
            | Code::CmsSignerInfoMalformed
            | Code::CmsNoSignedAttrs
            | Code::CmsSignedAttrsIncomplete
            | Code::CmsSignerCertNotFound
            | Code::DigestAlgUnsupported
            | Code::SignatureAlgUnsupported
            | Code::DigestMismatch
            | Code::SignatureInvalid
            | Code::SignerKeyMismatch => "R5",
            Code::SigFieldUnreachable | Code::SigObjectNotAtHint => "R6",
            Code::XrefSectionMalformed | Code::XrefTooManySections => "X1",
            Code::XrefPrevNotEarlier => "X1",
            Code::HybridConflict => "X5",
            Code::DocumentEncrypted
            | Code::ObjectOutsideRevision
            | Code::ObjectMissing
            | Code::ObjectFree
            | Code::ObjectHeaderMismatch
            | Code::ObjectMalformed
            | Code::ObjectStreamNested
            | Code::ObjectStreamMalformed
            | Code::StreamOutsideRevision
            | Code::UnsupportedFilter
            | Code::FilterDecodeFailed
            | Code::DictDuplicateKey
            | Code::DepthExceeded
            | Code::LimitExceeded => "X6",
            Code::CatalogMissing
            | Code::CatalogMalformed
            | Code::PageTreeMalformed
            | Code::PageNotFound
            | Code::PageResourcesMissing
            | Code::PageContentsMissing => "doc",
            Code::FontMalformed
            | Code::FontUnsupported
            | Code::ToUnicodeMalformed
            | Code::UnmappableText
            | Code::ContentStreamMalformed => "text",
            Code::ClaimMismatch | Code::FieldValueMissing | Code::FieldPredicateFalse => "claim",
            Code::LintRejected => "lint",
            Code::MalformedInput => "input",
        }
    }
}

impl fmt::Display for Code {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.name())
    }
}

/// A reject: the typed code plus a short human-readable detail (never part of the public values).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error {
    pub code: Code,
    pub detail: String,
}

impl Error {
    pub fn new(code: Code, detail: impl Into<String>) -> Self {
        Error { code, detail: detail.into() }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{} ({})", self.code.name(), self.detail)
    }
}

/// `E` defaults to [`Error`] so callers stay short while precise error types remain possible.
pub type Result<T, E = Error> = core::result::Result<T, E>;

impl From<Error> for u16 {
    fn from(e: Error) -> u16 {
        e.code.id()
    }
}

/// Return early with a typed reject.
#[macro_export]
macro_rules! bail {
    ($code:expr) => {
        return Err($crate::error::Error::new($code, $crate::error::Code::name($code).to_string()))
    };
    ($code:expr, $($arg:tt)*) => {
        return Err($crate::error::Error::new($code, ::alloc::format!($($arg)*)))
    };
}

/// All reject codes, for exhaustive tests ("every reject code").
pub const ALL_CODES: &[Code] = &[
    Code::SigObjectHeader,
    Code::SigObjectNotDict,
    Code::SigDictTypeUnsupported,
    Code::SigDictDuplicateKey,
    Code::ByteRangeMissing,
    Code::ByteRangeMalformed,
    Code::ContentsMissing,
    Code::ContentsNotHex,
    Code::ByteRangeShape,
    Code::SigDictInGap,
    Code::RevisionEndMalformed,
    Code::CmsMalformed,
    Code::CmsNotSignedData,
    Code::CmsSignerCount,
    Code::CmsSignerInfoMalformed,
    Code::CmsNoSignedAttrs,
    Code::CmsSignedAttrsIncomplete,
    Code::CmsSignerCertNotFound,
    Code::DigestAlgUnsupported,
    Code::SignatureAlgUnsupported,
    Code::DigestMismatch,
    Code::SignatureInvalid,
    Code::SignerKeyMismatch,
    Code::SigFieldUnreachable,
    Code::SigObjectNotAtHint,
    Code::XrefSectionMalformed,
    Code::XrefTooManySections,
    Code::XrefPrevNotEarlier,
    Code::DocumentEncrypted,
    Code::ObjectOutsideRevision,
    Code::ObjectMissing,
    Code::ObjectFree,
    Code::ObjectHeaderMismatch,
    Code::ObjectMalformed,
    Code::ObjectStreamNested,
    Code::ObjectStreamMalformed,
    Code::HybridConflict,
    Code::StreamOutsideRevision,
    Code::UnsupportedFilter,
    Code::FilterDecodeFailed,
    Code::DictDuplicateKey,
    Code::DepthExceeded,
    Code::LimitExceeded,
    Code::CatalogMissing,
    Code::CatalogMalformed,
    Code::PageTreeMalformed,
    Code::PageNotFound,
    Code::PageResourcesMissing,
    Code::PageContentsMissing,
    Code::FontMalformed,
    Code::FontUnsupported,
    Code::ToUnicodeMalformed,
    Code::UnmappableText,
    Code::ContentStreamMalformed,
    Code::ClaimMismatch,
    Code::FieldValueMissing,
    Code::FieldPredicateFalse,
    Code::LintRejected,
    Code::MalformedInput,
];
