# Gate (d): native vs SP1 guest verdict equality

Stratified sample of 40 runs (D1 CTRL, D3 + adaptive, D2 incl. annotations, false rejects and LTV).
ELF `spdf/elf/spdf-guest` sha256 `50e0f1def1882e691e6021d9bc0a817685e9abfa28d037ec2702793bd7d434db`; executor sp1-sdk (see PINS.md).
- identical verdicts: **40/40**


- cycles: min 880897, median 14285839, max 244122719 (instruction count from the executor report; load-independent)
