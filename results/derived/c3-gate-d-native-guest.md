# Gate (d): native vs SP1 guest verdict equality

Stratified sample of 40 runs (D1 CTRL, D3 + adaptive, D2 incl. annotations, false rejects and LTV).
ELF `spdf/elf/spdf-guest` sha256 `f418b906f9f44adbfe4abac0d455f1c4299f14b54067e1ae18b52ae19b1676a6`; executor sp1-sdk (see PINS.md).
- identical verdicts: **40/40**


- cycles: min 880897, median 13898503, max 244123622 (instruction count from the executor report; load-independent)
