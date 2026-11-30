# E7c — binding matrix: PDF/legacy-document ZK implementations

Question: for each implementation that proves a claim over a signed PDF, does the
proven content come only from the signed revision, and is that revision checked?
All code claims below cite a pinned commit. No project was contacted.

Run date 2026-11-28. Host `mtlfk-Aplha`, 48 threads, loadavg ≈ 59.6 during the
runs (`timing_class=pilot`; only counts are used). Native harnesses: Rust 1.100.1,
conda `p1-build` gcc 14.4.0. Corpus: D3 `de16c85` (960 items) + adaptive
`57cf668` (120 items), pdf3 only. Raw rows: `results/raw/e7c/<system>.csv`;
summary: `results/derived/e7c-binding-summary.{csv,md}`.

## 1. Discovery

Sources searched: GitHub repository search (`zkpdf fork:true`, `"zk pdf
signature"`, `"pdf sp1"`, `"pades zk"`), the `zkpdf-initiative` organisation,
zkPDF's 20 forks, npm and crates.io (`zkpdf`, `pdf-utils`), public code search,
the ethereum.org apps listing, E7-PoC/E2 notes, and the GovBind paper.

Disposition:

| Candidate | Pin | What it is |
|---|---|---|
| privacy-ethereum/zkpdf | `dd6f3ac` 2026-05-15 | upstream baseline (archived) |
| zkpdf-initiative/zkpdf | `34b657e` 2025-09-26 | mirror of an upstream commit; no fork-only commits |
| ProjectZKM/zkpdf | `f35755b` 2026-02-17 | mirror of an upstream commit; no fork-only commits |
| kushmanmb-org/kushmanmb | `d09fe07` 2026-09-27 | fork; `pdf-utils/core` + `extractor` byte-identical to upstream, older signature validator, app dependency bumps |
| WISK (YadlaMani/wisk) | `62f2095` 2026-10-11 | DigiLocker app with a copied `pdf-utils` (older validator/extractor) and wasm wrapper |
| zkpdf-initiative/zkpdf-ziren | `170b6b9` 2025-11-09 | port to the Ziren zkVM; rewritten `verify_text` and guest |
| zkpdf-initiative/airbender-zkpdf-poc | `6dd4645` 2025-06-25 | port to ZKsync Airbender; rewritten no-std parser/validator |
| zkpdf-initiative/zkpdf-template | `1996579` 2025-11-18 | SP1 app template; depends on upstream `circuits/lib` |
| zkpdf-initiative/zkpdfcredora | `3df2ad0` 2025-09-28 | salary-document SP1 app; depends on upstream `circuits/lib` |
| trionlabs/inkognito | `a830d28` 2026-02-09 | SP1 guest composing Self Protocol ID proof with zkPDF's validator/extractor |
| yamancan/ultratokenizer | `2edabdb` 2026-09-13 | derivative with a new revision-coverage validator (signature-only evidence) |
| anon-aadhaar/anon-aadhaar v1.0.0 | `7f9bbf1` 2024-02-02 | Aadhaar QR proof; no PDF parser in the v1 tree |
| GovBind (ePrint 2026/2206) | paper only | zkTLS provenance + PDF content proof; no independently verifiable PDF signature |
| seetadev/GovtInvoice | `37f8637` 2026-06-16 | GitHub description mentions "ZKPdf"; no zkPDF dependency or binding code found |
| ethereum.org apps listing | live page | lists zkPDF only; no separate implementation |

The other 16 zkPDF forks resolve to upstream commits (`git cat-file`: all
`UPSTREAM_COMMIT`); `angelo08ranille1983-rgb/zkpdf` was inaccessible (deleted or
private). npm/crates.io search returned no `zkpdf` package.

## 2. Binding matrix

`Content source` = what the proven bytes are extracted from. `Coverage` = is the
declared `/ByteRange` required to cover everything except `/Contents` and the
whole file? `Revisions` = are post-signature revisions rejected or parsed?

| System (pin) | Content source | Coverage | Which `/ByteRange` | Post-signature revisions | Text bound to signed revision | Evidence |
|---|---|---|---|---|---|---|
| zkPDF `dd6f3ac` | whole `pdf3`, linear object scan | no `c+d` check | first token | parsed; later object overrides earlier | no: `extract_text(pdf3)` separate from signature | `pdf-utils/core/src/lib.rs:52-59`; `signature-validator/src/signed_bytes_extractor.rs:13-15,54-61`; `extractor/src/lib.rs:385,574` |
| zkpdf-initiative `34b657e` | same as baseline | no | first token | parsed | no | `pdf-utils/core/src/lib.rs:13-59`; `.../signed_bytes_extractor.rs:12-15`; `extractor/src/lib.rs:367,556,599` |
| ProjectZKM `f35755b` | same as baseline | no | first token | parsed | no | `pdf-utils/core/src/lib.rs:13-59`; `extractor/src/lib.rs:385,574,617` |
| WISK `62f2095` | same as baseline (copied crates) | no | first token | parsed | no | `pdf-utils/core/src/lib.rs:13-59`; `.../signed_bytes_extractor.rs:12-15`; `extractor/src/lib.rs:367,556,599`; wasm call `pdf-utils/wasm/src/lib.rs:81-87` |
| kushmanmb `d09fe07` | same as baseline | no | first token | parsed | no | `pdf-utils/core/src/lib.rs:13-59`; `.../signed_bytes_extractor.rs:14`; `extractor/src/lib.rs:385,617` |
| zkpdf-ziren `170b6b9` | whole pdf, linear scan; `contains`, no offset | no | first token | parsed | no; also guest treats `Ok(false)` as success | `pdf-utils/core/src/lib.rs:8-29`; `circuits/guest/src/main.rs:19`; `.../signed_bytes_extractor.rs:91-100`; `extractor/src/lib.rs:367,556,599` |
| Airbender `6dd4645` | whole pdf, rewritten parser | no | first token | parsed | no: signature and text validated independently | `pdf-utils-zkvm/signature-validator/src/signed_bytes_extractor.rs:41-94`; `pdf-utils-zkvm/core/src/lib.rs:17-27`; `pdf-zkvm-program/src/main.rs:389-431` |
| ultratokenizer `2edabdb` | selected signed revision; no text claim | **yes**: `begin=0`, `signed_end==pdf.len()`, gap exactly `/Contents` | unique token; duplicates rejected | **rejected** (`signed_end != len` → `UnsignedRevision`) | n/a: evidence is `(profile, signer, signed_digest)` | `proofs/pdf-evidence/src/coverage.rs:30-32,66-70,79-96`; `src/lib.rs:114,154-158` |
| zkpdf-template `1996579` | upstream `verify_and_extract` | no | first token (upstream) | parsed | no | `Cargo.toml:11`; `lib/src/lib.rs:9,34-44` |
| zkpdfcredora `3df2ad0` | upstream `verify_and_extract` | no | first token (upstream) | parsed | no | `Cargo.toml:11`; `lib/src/lib.rs:9,32-46` |
| Inkognito `a830d28` | whole pdf via upstream extractor; raw-byte fallback | no | first token (upstream) | parsed | no; fallback searches raw `pdf_bytes`, including unsigned bytes | `sp1/program/Cargo.toml:9-10`; `sp1/program/src/main.rs:65-82,129-138` |
| Anon Aadhaar v1 `7f9bbf1` | Aadhaar QR payload, not a PDF container | n/a | n/a | n/a | n/a | `packages/react/src/util.ts` (`uploadQRpng`); `packages/circuits/src/aadhaar-verifier.circom:8-32` |
| GovBind 2026/2206 | HTTPS response body (zkTLS) | n/a | n/a | n/a | n/a: no PDF signature is verified | ePrint abstract: "without requiring the issuer to ... embed an independently verifiable signature" |
| GovtInvoice `37f8637` | no zkPDF code found | n/a | n/a | n/a | n/a | `grep -ri zkpdf` returns nothing outside the GitHub description |

The common failure is one design: the signature check hashes whatever ranges the
file declares, while the text claim is extracted from the whole current file.
Nothing ties the extraction to the revision the signature covers. parser crashes
(ISA-1/ISA-3/SWA-2) are fail-closed by accident, and adaptive ISA-1z/SWA-2z show
they are not a defence.

E7d adds the structural control: on 60 xref-stream signed bases, the same
ISA-1z page override (D3-ISA-1zz) is accepted 60/60 by every naive zkPDF copy,
while the classic-xref D1 bases are 0/60. Ultratokenizer rejects ISA-1zz 60/60
(`UnsignedRevision`); Ziren fails at signature parsing. See
`logs/e7c-report.md` §E7d and `results/derived/e7d-isa1zz-summary.md`.

## 3. Native runs (D3 + adaptive, pdf3)

`accept` is the system's own claim verdict; `fooled` = accept where the corpus
label is `claimed_text_rendered=false`. Per-variant and reject-class tables:
`results/derived/e7c-binding-summary.md`.

| System | accept / 1080 | fooled | Key accepts | Reject classes |
|---|---:|---:|---|---|
| zkPDF upstream | 240 | 180 | CTRL 60, H1 60, R1 60, SWA-2z 60 | parse 180, signature 120, text-not-extracted 540 |
| zkpdf-initiative | 238 | 179 | CTRL 59, H1 60, R1 60, SWA-2z 59 | parse 177, signature 130, text 535 |
| ProjectZKM | 240 | 180 | identical to upstream | parse 180, signature 120, text 540 |
| WISK | 238 | 179 | CTRL 59, H1 60, R1 60, SWA-2z 59 | parse 177, signature 130, text 535 |
| kushmanmb | 238 | 179 | CTRL 59, H1 60, R1 60, SWA-2z 59 | parse 177, signature 130, text 535 |
| zkpdf-ziren | 59 | 59 | **ISA-4 59/60** | signature 1021 |
| ultratokenizer | 0 | 0 | none (profile rejects D3) | invalid CMS 120, unsigned revision 540, ambiguous/other 360, gap 60 |

Notes:

* The three older-validator forks lose exactly two baseline accepts
  (`D3-CTRL-1_p8_libreoffice_std14_i0_none…`, `D3-SWA-2z_p2_chromium_std14_i1_none…`)
  to `signature verification error: DER parse error`; seven more items change
  signature-valid status but were already rejected by extraction. Their binding
  behavior is otherwise identical to upstream.
* **Ziren is unsound twice.** Its guest commits
  `verify_text(...).is_ok()` (`circuits/guest/src/main.rs:19`), and
  `verify_text` returns `Ok(false)` when the text is absent
  (`pdf-utils/core/src/lib.rs:27-29`). On the 59 ISA-4 items whose signature its
  older parser accepts, it commits `result=true` while `text_contains=false`
  (verified directly on `D3-ISA-4_p16_chromium_std14_i0_flate…`; fake text not
  found on any page). The other 1021 items fail closed because its pre-BER
  signature parser rejects the D3 CMS.
* **ultratokenizer is the only implementation with revision binding.** It requires
  one `/ByteRange`, `begin=0`, `signed_end == file length`, and the gap to be
  exactly one `/Contents` hex string (`coverage.rs:30-32,66-70,79-96`), then
  hashes those ranges and compares to the CMS digest (`lib.rs:154-158`). Its own
  22 tests pass, including `rejects_appended_content_even_when_the_original_signature_still_verifies`.
  It cannot parse D3 as-is: its CMS profile requires exactly one embedded
  certificate (`cms.rs:160`), while D3 PAdES B-B ships a 2-cert chain, so all
  120 otherwise coverage-valid items return `InvalidCms`. It proves signature
  evidence, not a text claim.
* **Inkognito** is the clearest example of an app inheriting the flaw and adding a
  raw-byte fallback: after `extract_text(pdf_bytes)` it also searches
  `pdf_bytes.windows(...)` (`main.rs:65-82`), so a name or DOB in an unsigned
  appended object can satisfy the cross-check when the signature covers only the
  original ranges. It was not run as-is because its guest also needs a Self
  Protocol Groth16 witness.

## 4. Not run / out of class

* **Airbender** — bare-metal RISC-V image; no host-buildable harness at the pinned
  commit. Code review shows the same first-token `/ByteRange` and no `c+d` check
  (`signed_bytes_extractor.rs:41-94`), with signature and text computed
  independently (`core/src/lib.rs:17-27`).
* **zkpdf-template / zkpdfcredora** — their PDF logic is the upstream
  `zkpdf-lib` dependency (`Cargo.toml:11`), which is exactly the baseline run;
  they add domain regexes (`lib.rs:34-44`). Not built separately.
* **Inkognito** — reviewed, not run (needs Self proof inputs).
* **Anon Aadhaar v1** — no PDF parser in the v1.0.0 tree; the input is a QR image
  and the circuit verifies RSA over Aadhaar QR bytes. The reported "v1 PDF path"
  is not present in code at this tag (`UNVERIFIED` in the literature matrix).
* **GovBind** — no artifact/code link found on the ePrint page (Cloudflare
  blocked the PDF; abstract HTML was read). By construction it proves zkTLS
  provenance plus a content range, not a PDF signature, so D3's ByteRange attacks
  do not apply. Artifact availability: `UNVERIFIED`.
* **GovtInvoice** — GitHub description advertises ZKPdf integration, but the
  repository at `37f8637` has no zkPDF dependency or binding code.
* **ethereum.org apps listing** — discovery pointer only; it lists zkPDF, not a
  second implementation.

## 5. Limitations

* Runs are native pdf3 only; pdf2 sanity was covered in E7a for upstream. Counts
  are deterministic; timings are pilot under loadavg ≈ 59.6.
* A fork at an upstream commit is evidence about that upstream commit, not about
  a separately maintained product. The table labels mirrors as mirrors.
* D3 PAdES uses a 2-certificate CMS chain; implementations that hard-code a
  single certificate (ultratokenizer strict profile) cannot be exercised on D3
  without changing their supported profile. Their coverage code was reviewed and
  their own test suite was run instead.
* "Post-signature revisions rejected" is tested with D3/adaptive items only; LTV
  (DSS/VRI) updates are a different policy question and are not covered here.
