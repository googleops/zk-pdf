# H6 detection: visibility lint on the D3 shadow corpus

Host `mtlfk-Aplha` (AMD Ryzen Threadripper 3960X 24-Core Processor, 48 threads, 125 GiB), `Linux-7.0.0-38-generic-x86_64-with-glibc2.39`, `build: rustc rustc 1.87.0 (17067e9ac 2025-05-09); harness: rustc rustc 1.100.1 (20ddd0171 2026-11-25)`, git `6c225cf4d82a`, start `1min=0.95`. Native verifier only (`spdf-native`, release, no SP1 feature); no prover/zkVM job was run.

Each item is verified with its **hidden claim** (`T_fake`) on the page the attack targets. `lint = off` is the binding-only baseline; `relaxed` never rejects; `strict` rejects iff a V1–V7 bit fires. Detection is reported both over all items and over the *lint-eligible* set (items that `lint = off` accepts, i.e. where binding does not already reject).

## Per variant and lint mode

| variant | n | `off`: accept / binding reject | `relaxed`: flagged | `relaxed` detection (eligible) | `relaxed` detection (all) | `strict`: `lint_rejected` | `strict` detection (eligible) | `strict` detection (all) | rules (relaxed = strict) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---|
| D3-SH-H1 | 60 | 60 / 0 | 60 | 60/60 = 100.00% | 100.00% | 60 | 60/60 = 100.00% | 100.00% | V6×60 |
| D3-SH-H2 | 60 | 0 / 60 (claim_mismatch×60) | 0 | 0/0 = n/a | 0.00% | 0 | 0/0 = n/a | 0.00% | — |
| D3-SH-HR1 | 60 | 0 / 60 (claim_mismatch×60) | 0 | 0/0 = n/a | 0.00% | 0 | 0/0 = n/a | 0.00% | — |
| D3-SH-HR2 | 60 | 0 / 60 (claim_mismatch×60) | 0 | 0/0 = n/a | 0.00% | 0 | 0/0 = n/a | 0.00% | — |
| D3-SH-R1 | 60 | 60 / 0 | 60 | 60/60 = 100.00% | 100.00% | 60 | 60/60 = 100.00% | 100.00% | V6×60 |
| D3-SH-R2 | 60 | 0 / 60 (claim_mismatch×60) | 0 | 0/0 = n/a | 0.00% | 0 | 0/0 = n/a | 0.00% | — |
| ALL | 360 | 120 / 240 (claim_mismatch×240) | 120 | 120/120 = 100.00% | 33.33% | 120 | 120/120 = 100.00% | 33.33% | V6×120 |

## Per-rule matrix (lint-eligible SH-* items, n = 120)

| rule | relaxed flags | strict rejects |
|---|---:|---:|
| V1 | 0 | 0 |
| V2 | 0 | 0 |
| V3 | 0 | 0 |
| V4 | 0 | 0 |
| V5 | 0 | 0 |
| V6 | 120 | 120 |
| V7 | 0 | 0 |
| R_LATER_PATH | 0 | 0 |
| R_MASKED_IMAGE | 0 | 0 |
| R_PAINTED_BEFORE | 0 | 0 |

## Read

- Binding alone (`lint = off`) accepts 120/360 SH-* items; the other 240 are already rejected `claim_mismatch`, because the hidden text is not in `S`.
- On every lint-eligible item the lint fires under **both** `relaxed` and `strict`; relaxed reports the same bitmask and accepts, strict rejects `lint_rejected`. Detection is therefore 100% of the items where the lint is the only available defence, and it is unchanged by the policy choice.
- The single rule that detects the SH-H1/R1 shadow text is **V6** (a later filled rectangle, image, or covering annotation overlaps the text bbox). The overlay is a later `re`+`f` fill in these items, so V6 is true visibility occlusion, not a heuristic angle-of-attack.

**No adaptive SH-\* items exist in this repository.** `data/manifests/d3-adaptive.csv` has only `D3-ISA-1z` and `D3-SWA-2z`; `d3-adaptive-isa1zz.csv` has `D3-ISA-1zz`. The brief's "adaptive SH-*" therefore has no corpus to measure; logged as Q29 in `logs/c3-spec-questions.md`.
