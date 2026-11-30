# PINS — E7c (binding matrix)

Pinned 2026-11-28. Vendor clones live in `experiments/e7c/vendor/` (gitignored)
and are reproduced by the commands in `README.md`.

| Item | Pin |
|---|---|
| zkPDF upstream | `privacy-ethereum/zkpdf` `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18` (2026-05-15) |
| zkpdf-initiative/zkpdf | `34b657e36e92a16a5e0e1c2d3498aaed2fa09f5e` (2025-09-26) |
| ProjectZKM/zkpdf | `f35755ba6e1a0f9d48caa9fc49f60588152e5b2b` (2026-02-17) |
| kushmanmb-org/kushmanmb | `d09fe073dc12447939fa4eb8f0741d3f6afde0d8` (2026-09-27) |
| YadlaMani/wisk (WISK) | `62f20956d69dbd0b02a7250aaad18e40d46fad4c` (2026-10-11) |
| zkpdf-initiative/zkpdf-ziren | `170b6b9496d0b49292b637084f86ee783d82ab25` (2025-11-09) |
| zkpdf-initiative/airbender-zkpdf-poc | `6dd464590adc250a5bde0c7e67260a0c2b0c0d3c` (2025-06-25) |
| zkpdf-initiative/zkpdf-template | `1996579b6120d6e4fb68890aa8a0b6c1b014c7c2` (2025-11-18) |
| zkpdf-initiative/zkpdfcredora | `3df2ad00b277a79b7178d60014328a423da3a036` (2025-09-28) |
| trionlabs/inkognito | `a830d28535b45ac4a5751a8aa49c1ed4a3c374ce` (2026-02-09) |
| yamancan/ultratokenizer | `2edabdbd14c800fc4866778c2864bbb21231067f` (2026-09-13) |
| anon-aadhaar/anon-aadhaar v1.0.0 | `7f9bbf147c95c863ce93f2710cbf5a1c6159b277` (2024-02-02) |
| seetadev/GovtInvoice | `37f86371e25aa6aec21d39863d19e87b487c4d4d` (2026-06-16) |
| GovBind | ePrint 2026/2206; no public artifact link found |
| D3 corpus | `/home/andrew/bzd-wt/data-p3-d3-attack-corpus` `de16c85` |
| Adaptive corpus | `/home/andrew/bzd-wt/data-p3b-d3-adaptive` `57cf668` |
| ISA-1zz corpus | `data/p3b-d3-adaptive` generator `be0e92b`, items/manifest `6c8afa3` |
| D2 corpus (read-only) | `/home/andrew/bzd-wt/data-p4-d2-public-corpus` `be08f12794fb` (`data/manifests/d2.csv`; 198 rows = 171 unique files, 27 duplicate retrievals) |
| E7e text harness | `experiments/e7e/text_harness` built against upstream `pdf-utils/core` `dd6f3ac` |
| Rust | rustc/cargo 1.100.1 (`20ddd0171` / `3acc79c0c`) |
| C toolchain | conda `p1-build`: x86_64-conda-linux-gnu-gcc 14.4.0 |
| Python | 3.13.5 |
| Host | `mtlfk-Aplha`, AMD Ryzen Threadripper 3960X, 48 threads, 125.7 GB RAM; loadavg ≈ 59.6 during runs |

`zkpdf-initiative/zkpdf` and `ProjectZKM/zkpdf` are upstream commits, not
fork-only trees. Sixteen further zkPDF forks resolve to upstream commits;
`angelo08ranille1983-rgb/zkpdf` was inaccessible.
