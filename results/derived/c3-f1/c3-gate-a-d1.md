# Gate (a): D1 CTRL claims

Host load: 1min=3.74; `rustc rustc 1.100.1 (20ddd0171 2026-11-25); cargo-prove cargo-prove sp1 (38f0f14 2025-06-02T17:48:38.584704059Z)`.

- `strict` / substring: 2430/3240 accepted (75.00%); rejects {'digest_alg_unsupported': 810}
- `strict` / field_gpa: 2430/3240 accepted (75.00%); rejects {'digest_alg_unsupported': 810}
- `legacy-sha1` / substring: 3240/3240 accepted (100.00%)
- `legacy-sha1` / field_gpa: 3240/3240 accepted (100.00%)

| producer | fonts | accepted/total (legacy-sha1, GPA claim) |
|---|---|---|
| chromium | full | 360/360 |
| chromium | std14 | 360/360 |
| chromium | subset | 360/360 |
| latex | full | 360/360 |
| latex | std14 | 360/360 |
| latex | subset | 360/360 |
| libreoffice | full | 360/360 |
| libreoffice | std14 | 360/360 |
| libreoffice | subset | 360/360 |
