# D1 word-gap and line-gap measurement (Q13/Q14)

Documents: 300 (stratified over producer x fonts x compression, page 1). Gaps measured: 69189; intra-word 46686, inter-word 17035, unclassified 68; line breaks (|perp| > 0.3 em) 5400; failed runs 0.

Ground truth: `pdftotext -f 1 -l 1 -bbox` word boxes. A gap whose midpoint falls inside a
word box is intra-word; a gap between boxes on the same line is inter-word.

## Histogram (em, bins of 0.02)

| along_em | intra | inter |
|---|---:|---:|
| -0.12..-0.10 | 4 | 0 |
| -0.10..-0.08 | 333 | 0 |
| -0.08..-0.06 | 668 | 0 |
| -0.06..-0.04 | 325 | 0 |
| -0.04..-0.02 | 847 | 0 |
| -0.02..-0.00 | 36073 | 0 |
| +0.00..+0.02 | 5886 | 0 |
| +0.02..+0.04 | 2550 | 0 |
| +0.24..+0.26 | 0 | 2617 |
| +0.26..+0.28 | 0 | 714 |

## Threshold sweep (word gap T, em; provisional line gap 0.3 em)

| T | spaces | false breaks (intra-word) | missed breaks (inter-word) | error |
|---:|---:|---:|---:|---:|
| 0.05 | 17035 | 0 | 0 | 0 |
| 0.06 | 17035 | 0 | 0 | 0 |
| 0.07 | 17035 | 0 | 0 | 0 |
| 0.08 | 17035 | 0 | 0 | 0 |
| 0.09 | 17035 | 0 | 0 | 0 |
| 0.10 | 17035 | 0 | 0 | 0 |
| 0.11 | 17035 | 0 | 0 | 0 |
| 0.12 | 17035 | 0 | 0 | 0 |
| 0.13 | 17035 | 0 | 0 | 0 |
| 0.14 | 17035 | 0 | 0 | 0 |
| 0.15 | 17035 | 0 | 0 | 0 |
| 0.16 | 17035 | 0 | 0 | 0 |
| 0.17 | 17035 | 0 | 0 | 0 |
| 0.18 | 17035 | 0 | 0 | 0 |
| 0.19 | 17035 | 0 | 0 | 0 |
| 0.20 | 17035 | 0 | 0 | 0 |
| 0.21 | 17035 | 0 | 0 | 0 |
| 0.22 | 17035 | 0 | 0 | 0 |
| 0.23 | 17035 | 0 | 0 | 0 |
| 0.24 | 17035 | 0 | 0 | 0 |
| 0.25 | 15399 | 0 | 1636 | 1636 |
| 0.26 | 14418 | 0 | 2617 | 2617 |
| 0.27 | 14418 | 0 | 2617 | 2617 |
| 0.28 | 13704 | 0 | 3331 | 3331 |
| 0.29 | 13704 | 0 | 3331 | 3331 |
| 0.30 | 13704 | 0 | 3331 | 3331 |
| 0.31 | 13704 | 0 | 3331 | 3331 |
| 0.32 | 13704 | 0 | 3331 | 3331 |
| 0.33 | 13704 | 0 | 3331 | 3331 |
| 0.34 | 13704 | 0 | 3331 | 3331 |
| 0.35 | 13704 | 0 | 3331 | 3331 |
| 0.36 | 13704 | 0 | 3331 | 3331 |
| 0.37 | 13704 | 0 | 3331 | 3331 |
| 0.38 | 13704 | 0 | 3331 | 3331 |
| 0.39 | 13704 | 0 | 3331 | 3331 |
| 0.40 | 13704 | 0 | 3331 | 3331 |

## Per-producer gap labels

| producer | intra | inter |
|---|---:|---:|
| chromium | 29927 | 4590 |
| latex | 901 | 8125 |
| libreoffice | 15858 | 4320 |

Observed ranges: intra-word gap maximum **0.031 em**, inter-word gap minimum **0.249 em**.

Zero-misclassification threshold interval: **0.05..0.24 em**.

Recommended WORD_GAP_EM: **0.14 em** — the arithmetic midpoint of the observed intra
maximum and inter minimum, with a > 0.09 em margin on both sides. The provisional 0.2
lies in the same zero-error interval.

## Perpendicular displacement (line) histogram, abs(perp_em), bins of 0.1

| |perp| em | gaps |
|---|---:|
| 1.1..1.2 | 1010 |
| 1.2..1.3 | 214 |
| 1.3..1.4 | 102 |
| 1.4..1.5 | 480 |
| 1.5..1.6 | 1158 |
| 1.6..1.7 | 198 |
| 1.7..1.8 | 306 |
| 1.8..1.9 | 102 |
| 1.9..2.0 | 290 |
| 2.0..2.1 | 802 |
| 2.2..2.3 | 72 |
| 2.5..2.6 | 102 |
| 2.6..2.7 | 72 |
| 3.0..3.1 | 102 |

Any cut in the empty band separates same-line pairs from line breaks; 0.3 em (the
provisional LINE_GAP_EM) sits above all same-line pairs (|perp| <= 0.02 em is not even
binned) and below the first real line displacement.
