# PINS — E7a (D3 corpus vs zkPDF native verify_text)

| Item | Pin |
|---|---|
| zkPDF vendor | commit `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18` (github.com/privacy-ethereum/zkpdf), fresh clone in `experiments/e7-poc/vendor/zkpdf` |
| Native harness | `experiments/e7-poc/harness` (`Cargo.lock` SHA-256 `5886c07dc3e9a1eb6f9673ad52f023366f317525142e57c084afc4c3cb86285f`) |
| Rust host | rustc/cargo 1.100.1 (20ddd0171 / 3acc79c0c) |
| SP1 CLI | `cargo-prove sp1 (38f0f14 2025-06-02T17:48:38Z)`, SP1 v5.0.0 |
| SP1 guest rust | `rustc 1.85.0-dev` (`+succinct`) |
| Native C toolchain | conda env `p1-build` / `~/.conda/envs/e7` gcc 16.2.0 for harness |
| D3 corpus | worktree `/home/andrew/bzd-wt/data-p3-d3-attack-corpus`, commit `de16c85` |
| Adaptive corpus | worktree `/home/andrew/bzd-wt/data-p3b-d3-adaptive`, generator `4e773f2`, items/manifests `57cf668`, 120 items |
| Python for runners | conda env `bzd-d1` (Python 3.11.18) |
| zkPDF sample base | not used; all items from D3 |
| Poppler / pyHanko | recorded per item in the D3 manifest; pyHanko 0.38.2 used for the copied verdict column |

The vendor clone, `.venv`, Rust `target/` and all D3/SP1 generated PDFs are
gitignored. No attack PDF, proof, or key is committed.
