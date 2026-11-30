# E7d — D2 ISA-1zz structural prevalence

Documents: 198. No D2 file was modified. Precondition: zkPDF's linear scan
must not hit a classic `xref`/`trailer` token before the appended page
object, i.e. every revision in the `/Prev` chain is an xref stream; the
document is unencrypted, has a supported RSA hash, and a page object.

| Measure | Met | Fraction |
|---|---:|---:|
| Unweighted | 0/198 | 0.0% |
| Publisher-weighted (`d2_weight_publisher`) | — | 0.0% |
| Country-weighted (`d2_weight_country`) | — | 0.0% |

## By xref family

| xref family | n | met | unweighted | publisher-weighted | country-weighted |
|---|---:|---:|---:|---:|---:|
| all xref streams | 0 | 0 | 0.0% | 0.0% | 0.0% |
| any classic | 198 | 0 | 0.0% | 0.0% | 0.0% |
| unknown/parse | 0 | 0 | 0.0% | 0.0% | 0.0% |

## By revision count

| computed revisions | n | met | unweighted |
|---:|---:|---:|---:|
| 1 | 80 | 0 | 0.0% |
| 11 | 1 | 0 | 0.0% |
| 14 | 1 | 0 | 0.0% |
| 2 | 40 | 0 | 0.0% |
| 3 | 72 | 0 | 0.0% |
| 4 | 4 | 0 | 0.0% |

## By page object location

| page object in ObjStm | n | met | unweighted |
|---|---:|---:|---:|
| False | 198 | 0 | 0.0% |

## Rejection reasons

| reason | n |
|---|---:|
| classic_xref_revision | 198 |

Raw rows: `results/raw/e7d/d2-preconditions.csv`. Weights are normalised by their observed sum (publisher sum 10, country sum 5).
