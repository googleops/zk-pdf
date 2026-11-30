# Stock zkPDF vs zkPDF-opt (same documents, profiled execute-only)

Reduction = (stock − opt) / stock. Cycles are deterministic and load-independent.

## D1 (300 docs)

| quantity | median | IQR |
|---|---:|---|
| total cycles reduction % | 25.6 | 10.1–38.2 |
| hash reduction % | 90.1 | 67.4–90.1 |
| RSA reduction % | 44.9 | -0.0–89.9 |
| parse reduction % | 0.0 | 0.0–0.2 |
| inflate reduction % | 0.0 | 0.0–0.0 |
| text reduction % | 0.0 | 0.0–0.0 |
| hash+parse share % stock → opt | 47.9 → 46.8 | |

## D2 (130 docs)

| quantity | median | IQR |
|---|---:|---|
| total cycles reduction % | 9.4 | 1.1–20.3 |
| hash reduction % | 90.1 | 0.0–90.1 |
| RSA reduction % | 89.9 | 89.9–89.9 |
| parse reduction % | 0.0 | 0.0–0.0 |
| inflate reduction % | 0.0 | 0.0–0.0 |
| text reduction % | 0.0 | 0.0–0.0 |
| hash+parse share % stock → opt | 20.0 → 15.5 | |

## pooled (430 docs)

| quantity | median | IQR |
|---|---:|---|
| total cycles reduction % | 19.9 | 8.1–32.5 |
| hash reduction % | 90.1 | 0.0–90.1 |
| RSA reduction % | 89.9 | -0.0–89.9 |
| parse reduction % | 0.0 | 0.0–0.1 |
| inflate reduction % | 0.0 | 0.0–0.0 |
| text reduction % | 0.0 | 0.0–0.0 |
| hash+parse share % stock → opt | 35.7 → 38.6 | |

## By algorithm / key class (pooled)

| key_bits | hash | n | total reduction % median | hash reduction % median | RSA reduction % median |
|---|---|---:|---:|---:|---:|
| 2048 | sha1 | 133 | 17.0 | 0.0 | 89.9 |
| 2048 | sha256 | 147 | 28.6 | 90.1 | 89.9 |
| 3072 | sha256 | 75 | 14.5 | 90.1 | -0.0 |
| 4096 | sha256 | 75 | 15.5 | 90.1 | -0.0 |
