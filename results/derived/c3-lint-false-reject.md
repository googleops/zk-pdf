# H6 false rejects: visibility lint on genuine D1 and D2 documents

Host `mtlfk-Aplha` (AMD Ryzen Threadripper 3960X 24-Core Processor, 48 threads, 125 GiB), `Linux-7.0.0-38-generic-x86_64-with-glibc2.39`, `build: rustc rustc 1.87.0 (17067e9ac 2025-05-09); harness: rustc rustc 1.100.1 (20ddd0171 2026-11-25)`, git `6c225cf4d82a`, start `1min=0.95`. Native verifier only (`spdf-native`, release, no SP1 feature); no prover/zkVM job was run.

Baseline for every rate is the set the verifier accepts with `lint = off` at the same hash policy (`legacy-sha1`, the policy under which gate (a)/(c) accepted these documents). Only the lint policy changes, so every flip is attributable to the lint and not to the hash policy. D1 uses the canonical CTRL substring claim and the gate-(a) C-field GPA claim; D2 uses the gate-(c) in-scope Poppler token (page 1).

## D1 (gate-(a) accepted set)

### claim `substring`

- baseline (`lint = off` accepts): **3240** documents
- `relaxed`: flagged (V1–V7) **0/3240 = 0.00%**; any flag incl. relaxed-only 0/3240 = 0.00%; lint rejects 0 by construction
- `strict`: `lint_rejected` **0/3240 = 0.00%**
- strict-rejecting rules: —
- relaxed flags: —

### claim `field_gpa`

- baseline (`lint = off` accepts): **3240** documents
- `relaxed`: flagged (V1–V7) **0/3240 = 0.00%**; any flag incl. relaxed-only 0/3240 = 0.00%; lint rejects 0 by construction
- `strict`: `lint_rejected` **0/3240 = 0.00%**
- strict-rejecting rules: —
- relaxed flags: —

### D1 by producer and image count (substring claim, `strict`)

| producer | images | n | `lint_rejected` | rate |
|---|---:|---:|---:|---:|
| chromium | 0 | 360 | 0 | 0.00% |
| chromium | 1 | 360 | 0 | 0.00% |
| chromium | 5 | 360 | 0 | 0.00% |
| latex | 0 | 360 | 0 | 0.00% |
| latex | 1 | 360 | 0 | 0.00% |
| latex | 5 | 360 | 0 | 0.00% |
| libreoffice | 0 | 360 | 0 | 0.00% |
| libreoffice | 1 | 360 | 0 | 0.00% |
| libreoffice | 5 | 360 | 0 | 0.00% |

All cells are 0: no D1 document is flagged after the Q28 fix (the image paint box is the CTM-transformed unit square, not `/Width`×`/Height`). The table is retained as a geometry regression check: before Q28, every latex/libreoffice document with an `i1`/`i5` image was a V6 false reject.

## D2 (gate-(c) in-scope accepted set)

### D2 in-scope claim

- baseline (`lint = off` accepts): **131** documents
- `relaxed`: flagged (V1–V7) **0/131 = 0.00%**; any flag incl. relaxed-only 5/131 = 3.82%; lint rejects 0 by construction
- `strict`: `lint_rejected` **0/131 = 0.00%**
- strict-rejecting rules: —
- relaxed flags: R_LATER_PATH×5

- **Publisher-weighted `strict` false-reject rate: 0.00%** (0.0000 of 7.8812 weight over the 131 accepted documents); publisher-weighted relaxed flag rate 0.00%.

| publisher | accepted docs | `strict` rejected | rate | weight share of baseline |
|---|---:|---:|---:|---:|
| Boletín Oficial de la República Argentina | 5 | 0 | 0.00% | 12.69% |
| Agencia Estatal Boletín Oficial del Estado | 40 | 0 | 0.00% | 12.69% |
| Prefeitura Municipal de Ibiporã | 22 | 0 | 0.00% | 10.34% |
| Prefeitura Municipal de Nova Friburgo | 7 | 0 | 0.00% | 8.07% |
| Prefeitura Municipal de Presidente Prudente | 17 | 0 | 0.00% | 8.63% |
| Prefeitura Municipal de São Luís | 30 | 0 | 0.00% | 9.52% |
| Badan Keamanan Laut Republik Indonesia | 5 | 0 | 0.00% | 12.69% |
| BBPOM di Pekanbaru | 1 | 0 | 0.00% | 12.69% |
| Diario Oficial El Peruano | 4 | 0 | 0.00% | 12.69% |

## Which rules drive false rejects

| rule | D1 substring (n=3240) | D1 GPA field (n=3240) | D2 in-scope (n=131) |
|---|---:|---:|---:|
| V1 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V2 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V3 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V4 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V5 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V6 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| V7 | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| R_LATER_PATH | 0 (0.00%) | 0 (0.00%) | 5 (3.82%) |
| R_MASKED_IMAGE | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |
| R_PAINTED_BEFORE | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) |

**No V1–V7 bit fires on any genuine D1/D2 document after the Q28 fix.** Before it, V6 was the only false-rejecting rule, driven entirely by image boxes scaled by `/Width`×`/Height`. The relaxed-only `R_LATER_PATH` bit still fires on 5 D2 documents (all Boletín Oficial de la República Argentina) but never rejects under either policy.

## Read against the H6 target (≤ 5%)

- `strict`, D1: 0.00% on the substring claim and 0.00% on the GPA field claim — **meets the ≤ 5% target**.
- `strict`, D2: 0.00% document-weighted, 0.00% publisher-weighted — **meets the target**.
- `relaxed`, D1/D2: 0 rejects by construction; the 5 D2 `R_LATER_PATH` flags are relaxed-only and a flagged-but-accepted document is not a false reject.
- `strict` loses no detection: it flags 100% of the lint-eligible SH-* items and is now the default policy (`Policy::default` and `spdf verify --lint`).
