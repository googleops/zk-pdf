# E7e — D2 structural prevalence for accepted variants

171 unique genuine D2 documents (198 manifest rows; 27 duplicate retrievals), read-only; no attacked copies. `structural` is
format availability; `zkpdf_met` additionally requires zkPDF to verify the
genuine signature (measured in the usability run).

| Variant / predicate | n | unweighted | publisher-weighted | country-weighted |
|---|---:|---:|---:|---:|
| SWA-2z structural | 171/171 | 100.0% | 100.0% | 100.0% |
| SWA-2z + zkPDF signature valid | 168/171 | 98.2% | 95.2% | 92.9% |
| USF structural (tokens removable) | 171/171 | 100.0% | 100.0% | 100.0% |
| ISA-1zz (E7d) | 0/171 | 0.0% | 0.0% | 0.0% |
| zkPDF genuine signature valid | 168/171 | 98.2% | 95.2% | 92.9% |

## SWA-2z by signature profile

| group | n | structural | zkPDF-met |
|---|---:|---:|---:|
| sig_subfilter=ETSI.CAdES.detached | 40 | 40/40 | 38/40 |
| sig_subfilter=adbe.pkcs7.detached | 64 | 64/64 | 63/64 |
| sig_subfilter=adbe.pkcs7.sha1 | 67 | 67/67 | 67/67 |
| hash_alg=sha1 | 67 | 67/67 | 67/67 |
| hash_alg=sha256 | 100 | 100/100 | 97/100 |
| hash_alg=sha512 | 4 | 4/4 | 4/4 |
| num_signatures=1 | 169 | 169/169 | 168/169 |
| num_signatures=4 | 2 | 2/2 | 0/2 |
| post_signature_content=dss_vri | 52 | 52/52 | 50/52 |
| post_signature_content=metadata_update | 4 | 4/4 | 4/4 |
| post_signature_content=none | 115 | 115/115 | 114/115 |

## Other accepted variants

| Variant | Basis | D2 prevalence |
|---|---|---|
| SWA-2z | file-level: valid signature + ByteRange + `/Contents`; original xref type irrelevant | see table |
| USF-1/2 | file-level: `/ByteRange` and `/Contents` present (171/171) but **no system accepted any USF item** | 0 impact |
| SH-H1 / SH-R1 | **pre-signing** workflow: attacker supplies the unsigned document; prevalence depends on the workflow, not on D2 files | not a file property |
| ISA-1/ISA-1z/ISA-1zz | xref-stream signed revision required (E7d) | 0/171 |

Weighted fractions normalise by the observed weight sums (publisher 10, country 5).

Raw: `results/raw/e7e/d2-variant-preconditions.csv`.
