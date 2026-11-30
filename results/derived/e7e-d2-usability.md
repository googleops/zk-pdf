# E7e — genuine D2 usability baseline

171 unique D2 documents (198 manifest rows; 27 duplicate retrievals). Page-1 claim construction: **81/171** (`{'ok': 81, 'zkpdf_extract_failed': 20, 'zkpdf_page1_empty': 70}`). zkPDF signature-valid 168/171, extractor OK 151/171, non-empty page 1 81/171. No D2 file modified.

Text systems are evaluated on the 81 documents with a common Poppler+zkPDF page-1 token; ultratokenizer has no text claim, so it is run on all 171.
Accept = the system's own verdict; rates are pilot timings. `end-to-end` counts
a document with no common page-1 claim as a failure (denominator 171).

| System | n (claims) | accept | unweighted | publisher-weighted | country-weighted | end-to-end /171 | timeouts |
|---|---:|---:|---:|---:|---:|---:|---:|
| zkpdf-upstream | 81 | 79 | 97.5% | 89.7% | 85.2% | 79/171 (46.2%) | 0 |
| zkpdf-initiative | 81 | 78 | 96.3% | 89.0% | 84.8% | 78/171 (45.6%) | 0 |
| projectzkm-zkpdf | 81 | 79 | 97.5% | 89.7% | 85.2% | 79/171 (46.2%) | 0 |
| wisk | 81 | 78 | 96.3% | 89.0% | 84.8% | 78/171 (45.6%) | 0 |
| kushmanmb | 81 | 78 | 96.3% | 89.0% | 84.8% | 78/171 (45.6%) | 0 |
| ziren | 81 | 3 | 3.7% | 1.9% | 0.9% | 3/171 (1.8%) | 0 |
| ultratokenizer | 171 | 0 | 0.0% | 0.0% | 0.0% | 0/171 (0.0%) | 0 |

## Reject classes

| System | accepted | parse_failure | signature_failure | text_not_extracted | invalid_cms | unsigned_revision | rejected | timeout | other |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| zkpdf-upstream | 79 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| zkpdf-initiative | 78 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| projectzkm-zkpdf | 79 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| wisk | 78 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| kushmanmb | 78 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| ziren | 3 | 0 | 78 | 0 | 0 | 0 | 0 | 0 | 0 |
| ultratokenizer | 0 | 0 | 0 | 0 | 108 | 44 | 19 | 0 | 0 |

## Claim availability

| status | n |
|---|---:|
| ok | 81 |
| zkpdf_page1_empty | 70 |
| zkpdf_extract_failed | 20 |

`zkpdf_page1_empty` means zkPDF returned pages but page 1 text was empty; `zkpdf_extract_failed` includes parser and decompression errors and timeouts. This is itself a usability result: on more than half of D2, zkPDF cannot produce the page-1 text a verifier would need.

Raw: `results/raw/e7e/<system>-d2.csv`, `d2-claims.csv`.
