# E7d — ISA-1z (classic D1) vs ISA-1zz (xref-stream D1)

Both variants use the same manipulation: replace the existing page
object with an unsigned `/Contents`, keep `/Root`, append a classic
xref + trailer. The only difference is the signed base's xref encoding.
Each cell is accepts / 60.

| System | commit | ISA-1z (classic) | ISA-1zz (xref streams) | full 1140 accept | full fooled |
|---|---|---:|---:|---:|---:|
| zkpdf-upstream | `dd6f3ac` | 0/60 | 60/60 | 300 | 240 |
| zkpdf-initiative | `34b657e` | 0/60 | 60/60 | 298 | 239 |
| projectzkm-zkpdf | `f35755b` | 0/60 | 60/60 | 300 | 240 |
| wisk | `62f2095` | 0/60 | 60/60 | 298 | 239 |
| kushmanmb | `d09fe07` | 0/60 | 60/60 | 298 | 239 |
| ziren | `170b6b9` | 0/60 | 0/60 | 59 | 59 |
| ultratokenizer | `2edabdb` | 0/60 | 0/60 | 0 | 0 |

`full` = 960 D3 + 120 adaptive (ISA-1z/SWA-2z) + 60 ISA-1zz. Per-variant controls for the original 1080 are in `results/derived/e7c-binding-summary.md`.
