# H1′: hash + parse share vs file size

Share = (hash + parse) / total zkVM cycles. Curves are 4-parameter logistic in log10(file bytes), bootstrap 1000; bins are median shares with bootstrap CIs. D1 and D2 are fitted separately because they are different document families; the pooled fit is shown to demonstrate that pooling is invalid here.

## Crossover (share = 60%)

| build | corpus | n | direction | 60% crossing | bootstrap 95% CI | A | L | R² |
|---|---|---:|---|---:|---|---:|---:|---:|
| stock | D1 | 300 | increasing | upward at 426 KiB | 374–474 KiB | 0.09 | 0.76 | 0.90 |
| stock | D2 | 130 | decreasing | none | — | 0.12 | 0.38 | 0.45 |
| stock | pooled | 430 | increasing | none | — | 0.15 | 0.46 | 0.24 |
| opt | D1 | 300 | increasing | upward at 646 KiB | 400–1002 KiB | 0.25 | 0.64 | 0.49 |
| opt | D2 | 132 | decreasing | downward at 171 KiB | 138–195 KiB | 0.08 | 1.00 | 0.67 |
| opt | pooled | 432 | increasing | none | — | 0.26 | 0.42 | 0.08 |

## H1′ threshold at ≥ 250 KiB

| build | corpus | n | share ≥ 60% | Wilson 95% CI | median share |
|---|---|---:|---:|---|---:|
| stock | D1 | 132 | 79% | 71–85% | 67.3% |
| stock | D2 | 102 | 7% | 3–13% | 17.3% |
| stock | pooled | 234 | 47% | 41–54% | 59.5% |
| opt | D1 | 132 | 51% | 42–59% | 60.3% |
| opt | D2 | 104 | 3% | 1–8% | 11.6% |
| opt | pooled | 236 | 30% | 24–36% | 45.9% |

## Binned medians

### stock

| bin | D1 n | D1 median % (95% CI) | D2 n | D2 median % (95% CI) |
|---|---:|---|---:|---|
| <10 KiB | 0 | — | 0 | — |
| 10–32 KiB | 39 | 14.8 (13.3–17.8) | 0 | — |
| 32–100 KiB | 69 | 21.3 (19.7–23.0) | 0 | — |
| 100–250 KiB | 60 | 42.9 (35.1–45.1) | 28 | 44.9 (40.3–46.4) |
| 250 KiB–1 MiB | 96 | 64.2 (61.9–66.5) | 32 | 27.3 (23.2–36.6) |
| 1–4 MiB | 36 | 73.7 (72.0–76.2) | 68 | 14.6 (11.5–15.4) |
| >4 MiB | 0 | — | 2 | 8.8 (2.0–15.5) |

### opt

| bin | D1 n | D1 median % (95% CI) | D2 n | D2 median % (95% CI) |
|---|---:|---|---:|---|
| <10 KiB | 0 | — | 0 | — |
| 10–32 KiB | 39 | 31.4 (10.0–40.6) | 0 | — |
| 32–100 KiB | 69 | 19.6 (15.0–22.6) | 0 | — |
| 100–250 KiB | 60 | 33.3 (29.8–47.1) | 28 | 60.2 (53.5–64.6) |
| 250 KiB–1 MiB | 96 | 54.7 (53.0–61.7) | 32 | 26.7 (23.9–30.6) |
| 1–4 MiB | 36 | 63.9 (60.9–69.5) | 70 | 7.1 (4.7–10.6) |
| >4 MiB | 0 | — | 2 | 8.4 (1.1–15.6) |

At ≥ 250 KiB, hash+parse is ≥ 60% for 79% of 132 docs (median 67.3%) on D1-stock, 51% of 132 docs (median 60.3%) on D1-opt, 7% of 102 docs (median 17.3%) on D2-stock and 3% of 104 docs (median 11.6%) on D2-opt. H1′ as stated therefore holds for stock zkPDF on the D1 transcripts but not for opt zkPDF (the precompiles remove hash/RSA cycles) and not for D2, where text extraction dominates large bulletins. On D2 the fitted share *decreases* with size (the pathological text cost grows faster than hash+parse), so there is no upward crossover; the D2 logistic R² is low and the bin medians are the trustworthy summary. The crossover is family- and build-specific; see `c2-breakdown.csv` for the category shares.
