# C2 cost model: cycles from PDF features

D1 sample = training distribution; D2 = external validation (never used in fitting). Cycles come from execute-only profiled runs (`results/raw/c2/c2-runs.csv`). OLS CIs are analytic; Huber (IRLS, c=1.345) CIs are percentile bootstrap (500 resamples). Held-out = 20% of D1; CV = 5-fold on D1.

## stock zkPDF

### Headline coefficients (cycles per unit)

| model | method | feature | coefficient | 95% CI | unit |
|---|---|---|---:|---|---|
| hash | OLS | sha_blocks:sha1 | 1,590.1 | [1,590.0, 1,590.1] | cycles per 64-byte SHA block |
| hash | OLS | sha_blocks:sha256 | 3,829.1 | [3,829.1, 3,829.1] | cycles per 64-byte SHA block |
| parse | OLS | num_objects | 18,792.1 | [18,582.3, 19,001.9] | cycles per object |
| parse | OLS | signed_bytes | 48.2 | [48.0, 48.5] | cycles per byte |
| parse | OLS | num_streams | 60,721.2 | [34,345.1, 87,097.2] | cycles per stream |
| rsa | OLS | intercept | 9,967,854.2 | [9,965,680.2, 9,970,028.3] | cycles per signature |
| rsa | OLS | key_bits=3072 | 11,964,920.7 | [11,961,155.2, 11,968,686.2] | cycles per signature |
| rsa | OLS | key_bits=4096 | 28,667,736.2 | [28,663,970.7, 28,671,501.7] | cycles per signature |
| inflate | OLS | content_stream_inflated_bytes | 151.9 | [110.1, 193.7] | cycles per byte |
| io | OLS | file_bytes | 16.6 | [16.5, 16.7] | cycles per byte |

`rsa` intercept = RSA-2048 baseline; `key_bits=3072/4096` are increments over it.

### total_portable coefficients (OLS, adjusted effects)

| feature | coefficient | 95% CI | unit |
|---|---:|---|---|
| intercept | -16,059.8 | [-4,246,677.7, 4,214,558.2] | cycles |
| signed_bytes | 118.4 | [115.8, 121.0] | cycles per byte |
| num_objects | 30,550.6 | [28,443.1, 32,658.2] | cycles per object |
| num_streams | 167,151.0 | [-52,962.8, 387,264.9] | cycles per stream |
| pages | 1,022,134.6 | [724,538.4, 1,319,730.8] | cycles per page |
| content_stream_compressed_bytes | -259.4 | [-548.8, 30.0] | cycles per byte |
| content_stream_inflated_bytes | -35.2 | [-327.3, 256.8] | cycles per byte |
| num_revisions | -97,843.3 | [-879,378.9, 683,692.3] | cycles per revision |
| hash_alg=sha256 | 14,449,866.4 | [11,709,459.8, 17,190,273.1] | cycles (level shift) |
| key_bits=3072 | 11,811,348.2 | [9,068,663.7, 14,554,032.7] | cycles per signature |
| key_bits=4096 | 28,868,194.8 | [26,122,562.2, 31,613,827.5] | cycles per signature |

### Total-cycles model metrics

| model | method | R² train | R² 20% test | MAPE test % | MdAPE test % | CV MAPE % | CV R² | D2 MAPE % | D2 MAPE w % | D2 MdAPE % | D2 MAPE (no SHA-512) % | D2 R² |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| total | ols | 0.991 | 0.980 | 14.0 | 5.9 | 12.4 ± 1.5 | 0.990 | 60.1 | 51.0 | 67.8 | 60.1 | -0.193 |
| total | huber | 0.988 | 0.970 | 9.4 | 2.1 | 7.4 ± 1.3 | 0.987 | 55.2 | 50.4 | 62.7 | 55.2 | -0.192 |
| total_portable | ols | 0.991 | 0.979 | 13.9 | 4.5 | 12.1 ± 2.3 | 0.990 | 57.3 | 54.5 | 56.5 | 57.3 | -0.194 |
| total_portable | huber | 0.987 | 0.970 | 9.9 | 3.2 | 7.6 ± 1.6 | 0.987 | 51.4 | 51.6 | 49.0 | 51.4 | -0.193 |
| hash | ols | 1.000 | 1.000 | 0.1 | 0.0 | 0.1 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | 1.000 |
| hash | huber | 1.000 | 1.000 | 0.1 | 0.0 | 0.1 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | 1.000 |
| parse | ols | 0.999 | 0.999 | 3.5 | 3.0 | 3.3 ± 0.4 | 0.999 | 64.8 | 51.2 | 23.7 | 64.8 | -0.423 |
| parse | huber | 0.999 | 0.999 | 1.4 | 0.4 | 1.6 ± 0.2 | 0.999 | 59.7 | 49.7 | 21.5 | 59.7 | -0.166 |
| rsa | ols | 1.000 | 1.000 | 0.0 | 0.0 | 0.0 ± 0.0 | 1.000 | 0.1 | 0.1 | 0.2 | 0.1 | -0.031 |
| rsa | huber | 1.000 | 1.000 | 0.1 | 0.0 | 0.0 ± 0.0 | 1.000 | 0.1 | 0.1 | 0.2 | 0.1 | -0.031 |
| inflate | ols | 0.627 | 0.468 | 44681300286216736.0 | 2462522948786022.5 | 43350039198536912.0 ± 6608979444461199.0 | 0.597 | 70.2 | 65.2 | 72.9 | 70.2 | 0.047 |
| inflate | huber | 0.552 | 0.485 | 31992547955516824.0 | 1368983928347783.5 | 28168485379135252.0 ± 5026537781034350.0 | 0.538 | 75.2 | 75.3 | 78.3 | 75.2 | 0.125 |
| text | ols | 0.958 | 0.964 | 29.0 | 15.0 | 30.1 ± 1.7 | 0.957 | 73.6 | 77.3 | 78.7 | 73.6 | -0.193 |
| text | huber | 0.954 | 0.958 | 22.6 | 12.2 | 24.6 ± 2.1 | 0.953 | 72.2 | 77.5 | 78.1 | 72.2 | -0.193 |
| commit | ols | 0.000 | -0.001 | 1.2 | 0.9 | 1.3 ± 0.0 | -0.001 | 1.2 | 1.2 | 0.9 | 1.2 | -0.006 |
| commit | huber | -0.231 | -0.219 | 0.8 | 0.2 | 0.9 ± 0.1 | -0.231 | 0.8 | 0.7 | 0.2 | 0.8 | -0.175 |
| io | ols | 0.999 | 0.999 | 10.2 | 2.8 | 9.3 ± 0.6 | 0.999 | 1.4 | 1.2 | 1.2 | 1.4 | 0.999 |
| io | huber | 0.999 | 0.999 | 4.1 | 2.0 | 3.6 ± 0.5 | 0.999 | 1.6 | 1.5 | 1.2 | 1.6 | 0.998 |
| other | ols | 0.999 | 0.999 | 7.2 | 5.7 | 7.4 ± 1.0 | 0.998 | 56.4 | 56.2 | 62.7 | 56.4 | -0.207 |
| other | huber | 0.998 | 0.999 | 7.0 | 5.7 | 7.4 ± 1.0 | 0.998 | 56.5 | 55.8 | 66.2 | 56.5 | -0.208 |
| additive | ols | 0.999 | 0.999 | 3.3 | 1.3 | 3.6 ± 0.4 | 0.999 | 50.7 | 50.7 | 47.0 | 50.7 | -0.188 |
| additive | huber | 0.998 | 0.998 | 3.2 | 1.1 | 3.6 ± 0.6 | 0.998 | 50.9 | 51.7 | 48.5 | 50.9 | -0.190 |

### Per-category model fit (OLS)

| category | R² 20% test | sMAPE test % | CV sMAPE % | D2 sMAPE % |
|---|---:|---:|---:|---:|
| hash | 1.000 | 0.1 | 0.1 | 0.0 |
| parse | 0.999 | 3.5 | 3.3 | 39.6 |
| rsa | 1.000 | 0.0 | 0.0 | 0.1 |
| inflate | 0.468 | 124.8 | 120.0 | 97.0 |
| text | 0.964 | 29.4 | 32.1 | 119.9 |
| commit | -0.001 | 1.2 | 1.3 | 1.2 |
| io | 0.999 | 12.1 | 10.9 | 1.4 |
| other | 0.999 | 7.1 | 7.3 | 93.5 |

`total_portable` max VIF: 3.4 (num_streams); coefficients are adjusted effects, not marginal rates.

## zkPDF-opt

### Headline coefficients (cycles per unit)

| model | method | feature | coefficient | 95% CI | unit |
|---|---|---|---:|---|---|
| hash | OLS | sha_blocks:sha1 | 1,590.1 | [1,590.0, 1,590.1] | cycles per 64-byte SHA block |
| hash | OLS | sha_blocks:sha256 | 378.1 | [378.0, 378.1] | cycles per 64-byte SHA block |
| parse | OLS | num_objects | 18,791.6 | [18,581.8, 19,001.3] | cycles per object |
| parse | OLS | signed_bytes | 48.2 | [48.0, 48.5] | cycles per byte |
| parse | OLS | num_streams | 60,678.5 | [34,305.6, 87,051.5] | cycles per stream |
| rsa | OLS | intercept | 1,008,235.1 | [1,006,138.1, 1,010,332.2] | cycles per signature |
| rsa | OLS | key_bits=3072 | 20,924,678.8 | [20,921,046.7, 20,928,311.0] | cycles per signature |
| rsa | OLS | key_bits=4096 | 37,627,494.3 | [37,623,862.1, 37,631,126.4] | cycles per signature |
| inflate | OLS | content_stream_inflated_bytes | 151.9 | [110.1, 193.7] | cycles per byte |
| io | OLS | file_bytes | 16.6 | [16.5, 16.7] | cycles per byte |

`rsa` intercept = RSA-2048 baseline; `key_bits=3072/4096` are increments over it.

### total_portable coefficients (OLS, adjusted effects)

| feature | coefficient | 95% CI | unit |
|---|---:|---|---|
| intercept | 6,759,113.6 | [4,279,398.2, 9,238,829.0] | cycles |
| signed_bytes | 72.8 | [71.3, 74.3] | cycles per byte |
| num_objects | 29,587.2 | [28,351.9, 30,822.5] | cycles per object |
| num_streams | 296,544.9 | [167,528.4, 425,561.5] | cycles per stream |
| pages | 872,772.8 | [698,341.1, 1,047,204.5] | cycles per page |
| content_stream_compressed_bytes | -174.2 | [-343.8, -4.6] | cycles per byte |
| content_stream_inflated_bytes | 244.1 | [72.9, 415.3] | cycles per byte |
| num_revisions | -160,592.7 | [-618,678.5, 297,493.1] | cycles per revision |
| hash_alg=sha256 | -8,269,442.1 | [-9,875,691.8, -6,663,192.5] | cycles (level shift) |
| key_bits=3072 | 20,939,254.3 | [19,331,669.6, 22,546,839.1] | cycles per signature |
| key_bits=4096 | 36,972,688.9 | [35,363,376.1, 38,582,001.7] | cycles per signature |

### Total-cycles model metrics

| model | method | R² train | R² 20% test | MAPE test % | MdAPE test % | CV MAPE % | CV R² | D2 MAPE % | D2 MAPE w % | D2 MdAPE % | D2 MAPE (no SHA-512) % | D2 R² |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| total | ols | 0.994 | 0.988 | 12.5 | 3.7 | 12.4 ± 1.0 | 0.993 | 62.7 | 58.0 | 66.4 | 62.7 | -0.210 |
| total | huber | 0.993 | 0.985 | 9.7 | 5.0 | 9.0 ± 1.0 | 0.993 | 62.4 | 57.1 | 70.3 | 62.4 | -0.210 |
| total_portable | ols | 0.994 | 0.988 | 13.1 | 4.1 | 13.3 ± 0.8 | 0.993 | 59.4 | 60.0 | 55.2 | 59.4 | -0.210 |
| total_portable | huber | 0.993 | 0.985 | 10.3 | 4.0 | 10.2 ± 1.2 | 0.992 | 58.5 | 59.2 | 56.5 | 58.5 | -0.211 |
| hash | ols | 1.000 | 1.000 | 0.2 | 0.1 | 0.2 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | 1.000 |
| hash | huber | 1.000 | 1.000 | 0.2 | 0.1 | 0.2 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | 1.000 |
| parse | ols | 0.999 | 0.999 | 3.6 | 3.0 | 3.3 ± 0.4 | 0.999 | 64.5 | 51.1 | 24.0 | 64.5 | -0.429 |
| parse | huber | 0.999 | 0.999 | 1.4 | 0.5 | 1.6 ± 0.2 | 0.999 | 59.5 | 49.6 | 21.8 | 59.5 | -0.174 |
| rsa | ols | 1.000 | 1.000 | 0.0 | 0.0 | 0.0 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | -0.016 |
| rsa | huber | 1.000 | 1.000 | 0.0 | 0.0 | 0.0 ± 0.0 | 1.000 | 0.0 | 0.0 | 0.0 | 0.0 | -0.016 |
| inflate | ols | 0.627 | 0.468 | 44681300286216736.0 | 2462522948786022.5 | 43350039198536912.0 ± 6608979444461199.0 | 0.597 | 70.3 | 65.4 | 73.7 | 70.3 | 0.040 |
| inflate | huber | 0.552 | 0.485 | 31992547955516824.0 | 1368983928347783.5 | 28168485379135252.0 ± 5026537781034350.0 | 0.538 | 75.3 | 75.4 | 78.5 | 75.3 | 0.118 |
| text | ols | 0.958 | 0.964 | 29.0 | 15.0 | 30.1 ± 1.7 | 0.957 | 74.0 | 77.6 | 79.5 | 74.0 | -0.208 |
| text | huber | 0.954 | 0.958 | 22.6 | 12.2 | 24.6 ± 2.1 | 0.953 | 72.6 | 77.8 | 78.5 | 72.6 | -0.208 |
| commit | ols | 0.000 | -0.001 | 5.2 | 3.6 | 5.4 ± 0.1 | -0.001 | 5.2 | 4.9 | 3.6 | 5.2 | -0.008 |
| commit | huber | -0.231 | -0.219 | 3.7 | 0.7 | 4.0 ± 0.2 | -0.231 | 3.7 | 3.0 | 0.7 | 3.7 | -0.170 |
| io | ols | 0.999 | 0.999 | 10.2 | 2.8 | 9.3 ± 0.6 | 0.999 | 1.4 | 1.2 | 1.2 | 1.4 | 0.999 |
| io | huber | 0.999 | 0.999 | 4.1 | 2.0 | 3.6 ± 0.5 | 0.999 | 1.6 | 1.5 | 1.1 | 1.6 | 0.998 |
| other | ols | 0.999 | 0.999 | 7.3 | 5.8 | 7.5 ± 1.0 | 0.998 | 57.2 | 57.2 | 62.9 | 57.2 | -0.222 |
| other | huber | 0.998 | 0.999 | 7.2 | 5.8 | 7.6 ± 1.1 | 0.998 | 57.3 | 56.7 | 66.7 | 57.3 | -0.222 |
| additive | ols | 0.998 | 0.998 | 5.1 | 1.5 | 5.4 ± 0.7 | 0.998 | 56.8 | 58.3 | 54.6 | 56.8 | -0.208 |
| additive | huber | 0.997 | 0.997 | 4.7 | 1.4 | 5.4 ± 0.9 | 0.997 | 56.8 | 59.6 | 56.8 | 56.8 | -0.209 |

### Per-category model fit (OLS)

| category | R² 20% test | sMAPE test % | CV sMAPE % | D2 sMAPE % |
|---|---:|---:|---:|---:|
| hash | 1.000 | 0.2 | 0.2 | 0.0 |
| parse | 0.999 | 3.5 | 3.3 | 39.8 |
| rsa | 1.000 | 0.0 | 0.0 | 0.0 |
| inflate | 0.468 | 124.8 | 120.0 | 97.5 |
| text | 0.964 | 29.4 | 32.1 | 121.1 |
| commit | -0.001 | 5.1 | 5.3 | 5.1 |
| io | 0.999 | 12.1 | 10.9 | 1.4 |
| other | 0.999 | 7.3 | 7.5 | 95.2 |

`total_portable` max VIF: 3.4 (num_streams); coefficients are adjusted effects, not marginal rates.

`total` includes producer dummies (D1 only); `total_portable` omits producer so the D2 validation is not an extrapolation on unseen producer levels. `additive` sums the per-category models (negative category predictions clipped at zero).

## D2-only 5-fold CV (diagnostic, not external validity)

| build | model | method | n | CV MAPE % | CV MdAPE % | CV R² |
|---|---|---|---:|---:|---:|---:|
| stock | total_portable | ols | 130 | 1403.4 | 208.9 | 0.256 |
| stock | additive | ols | 130 | 2206.4 | 292.8 | 0.084 |
| stock | total_portable | huber | 130 | 1148.0 | 127.5 | 0.094 |
| stock | additive | huber | 130 | 110.6 | 73.5 | -0.155 |
| opt | total_portable | ols | 132 | 2074.2 | 233.4 | 0.219 |
| opt | additive | ols | 132 | 3231.0 | 284.8 | 0.107 |
| opt | total_portable | huber | 132 | 1805.9 | 123.4 | 0.052 |
| opt | additive | huber | 132 | 232.5 | 84.1 | -0.169 |

If D2-only CV is much better than the D1→D2 external numbers, the functional form is adequate but the coefficients do not transfer across document families. OLS is distorted by the text-cost outlier; Huber is the robust reference.
