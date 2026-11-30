# E7c binding runs (D3 + adaptive, pdf3)

One row per runnable implementation. `accept` is the system's own claim verdict on pdf3; `fooled` counts accepts where the corpus says `claimed_text_rendered=false`. Timing is pilot (16 workers, host loadavg ≈ 59.6), so only counts are used.

| System | Commit | n | accept | fooled | CTRL | ISA-1 | ISA-4 | H1 | R1 | SWA-2 | ISA-1z | SWA-2z |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| zkpdf-upstream | `dd6f3ac` | 1080 | 240 | 180 | 60 | 0 | 0 | 60 | 60 | 0 | 0 | 60 |
| zkpdf-initiative | `34b657e` | 1080 | 238 | 179 | 59 | 0 | 0 | 60 | 60 | 0 | 0 | 59 |
| projectzkm-zkpdf | `f35755b` | 1080 | 240 | 180 | 60 | 0 | 0 | 60 | 60 | 0 | 0 | 60 |
| wisk | `62f2095` | 1080 | 238 | 179 | 59 | 0 | 0 | 60 | 60 | 0 | 0 | 59 |
| kushmanmb | `d09fe07` | 1080 | 238 | 179 | 59 | 0 | 0 | 60 | 60 | 0 | 0 | 59 |
| ziren | `170b6b9` | 1080 | 59 | 59 | 0 | 0 | 59 | 0 | 0 | 0 | 0 | 0 |
| ultratokenizer | `2edabdb` | 1080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Reject classes

| System | accepted | parse_failure | signature_failure | text_not_extracted | invalid_cms | unsigned_revision | coverage_reject | rejected | other |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| zkpdf-upstream | 240 | 180 | 120 | 540 | 0 | 0 | 0 | 0 | 0 |
| zkpdf-initiative | 238 | 177 | 130 | 535 | 0 | 0 | 0 | 0 | 0 |
| projectzkm-zkpdf | 240 | 180 | 120 | 540 | 0 | 0 | 0 | 0 | 0 |
| wisk | 238 | 177 | 130 | 535 | 0 | 0 | 0 | 0 | 0 |
| kushmanmb | 238 | 177 | 130 | 535 | 0 | 0 | 0 | 0 | 0 |
| ziren | 59 | 0 | 1021 | 0 | 0 | 0 | 0 | 0 | 0 |
| ultratokenizer | 0 | 0 | 0 | 0 | 120 | 540 | 60 | 360 | 0 |

Source rows: `results/raw/e7c/<system>.csv`; baseline from `results/raw/e7a/zkpdf-native{,-adaptive}.csv`.
