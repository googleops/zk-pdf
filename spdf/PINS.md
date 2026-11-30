# PINS — SPDF (C3) toolchain, crates, artifacts, data

Everything below was resolved by the committed `spdf/Cargo.lock` and recorded on 2026-11-29.
Host: AMD Ryzen Threadripper 3960X (24C/48T), 125 GiB RAM, Ubuntu 24.04.2, kernel
7.0.0-38-generic.

## Rust

- Toolchain used inside `spdf/`: **1.87.0** (`spdf/rust-toolchain`), installed by rustup in user
  space. It is *not* the shared rustup default (1.100.1); no shared toolchain was touched.
- Host default (for the harness scripts): rustc 1.100.1 (20ddd0171 2026-11-25), cargo 1.100.1.

## SP1 v5

| Item | Pin |
|---|---|
| `cargo-prove` | `sp1 (38f0f14 2025-06-02T17:48:38.584704059Z)` |
| `sp1up` install root | `~/.sp1` (shared; installed by P1, not modified here) |
| `sp1-zkvm` (guest) | `=5.0.0` (exact, `spdf/spdf-guest/Cargo.toml`) |
| `sp1-sdk` (host executor) | 5.0.4 (lockfile; pulled by feature `sp1`) |
| `sp1-core-executor` / `sp1-lib` | 5.0.0 / 5.0.0 |
| Patches (precompile, as zkPDF-opt) | `sha2` = `sp1-patches/RustCrypto-hashes` tag `patch-sha2-0.10.9-sp1-4.0.0`; `rsa` = `sp1-patches/RustCrypto-RSA` tag `patch-0.9.6-sp1-5.0.0` |
| Guest ELF | `spdf/elf/spdf-guest`, 1,817,068 bytes, sha256 `50e0f1def1882e691e6021d9bc0a817685e9abfa28d037ec2702793bd7d434db` |

Build: `cd spdf/spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf`
(not committed; `.gitignore`d; the sha256 above is the pin). `spdf/elf/` is reproducible from the
lockfile and this command.

**No circuit artifact / vk in this task.** Gate (d) uses the SP1 *executor* only
(`sp1-sdk` `ProverClient::execute`), which runs the guest on the RISC-V emulator and returns the
committed public values plus an instruction-count report. No proof is generated, so no
`groth16`/`plonk` vk hash is recorded here. Proving cost is an orchestrator quiet-window activity
(see P1 report §5 for the zkPDF-opt numbers to compare against).

## Crates (lockfile)

`miniz_oxide` 0.7.4 (used directly; 0.8.5 also present transitively via sp1), `sha1` 0.10.6,
`sha2` 0.10.9 (patched), `rsa` 0.9.6 (patched), `p256` 0.13.2 (dev/test only), `digest` 0.10.7,
`serde` 1.0.219, `bincode` 1.3.3, `hex` 0.4.3, `clap` 4.5.34, `serde_json` 1.0.140,
`rand` 0.8.5 (testkit only).

`spdf-core` is `no_std + alloc`; the only `std` crates in the guest dependency tree are the
patched SP1 ones. `spdf-core` has no `unsafe` and no host-only dependency (`sp1-sdk` is behind the
native `sp1` feature and never enters the guest).

## Data (canonical store, not duplicated in the worktree)

| Dataset | Location | Manifest |
|---|---|---|
| D1 | `/home/andrew/zk-data/d1/` | `data/manifests/d1.csv`, `d1-groundtruth.jsonl` |
| D2 | `/home/andrew/zk-data/d2/` | `data/manifests/d2.csv` |
| D3 | `/home/andrew/zk-data/d3/items/<item>/pdf3.pdf` | `data/manifests/d3.csv`, `d3-adaptive.csv`, `d3-adaptive-isa1zz.csv` |
| PKI | `/home/andrew/zk-data/pki` | RSA-2048/3072/4096 issuer keys + certs |

## Claim construction (gate c)

`pdftotext` 24.02.0 (Poppler), `-f 1 -l 1 -enc UTF-8`. Claims are tokens of ≥ 12 non-space
characters. Python 3.12.3 for the harness (`experiments/c3-spdf/gates.py`). No network, no
external service: all decoding and verification is local.

## H3′ branch artifacts (2026-11-29)

Added by `exp/h3-efficiency`; the C3 pins above still describe the toolchain and crates.

| Artifact | sha256 | Notes |
|---|---|---|
| `spdf/elf/spdf-guest` (plain, headline cycles) | `2ef92ec16668011296258193256117b5336df9f0a6dfb46570ae945d6055a6ac` | 1,782,556 bytes; default features; byte-identical to the pre-instrumentation ELF built at `b0e41dd` |
| `spdf/elf/spdf-guest-prof` (profile) | `d175d1338364f6c48561eb094e7e4d4c2f113cb77f92bef070f6fbedcd9253cf` | 1,783,304 bytes; `cargo prove build --features profile` |
| `spdf/target/release/spdf` (host executor CLI) | `d4b83fd409bf37b5f963b5eae5d4a52b010084f152876ca968d074d1e9e942cc` | 43,738,216 bytes; `-p spdf-native --features sp1` |
| `spdf/target/debug/spdf` (native verifier) | `7a38af3d5a11490944e3eded842837f6f314961bb4d098c39582a05de32908f7` | 25,523,184 bytes |

Profile feature: `spdf-guest/profile = ["spdf-core/profile"]`;
`spdf-core/profile = ["dep:sp1-zkvm"]` (`sp1-zkvm = "=5.0.0"`, optional). Markers are compiled
only under `all(feature = "profile", target_os = "zkvm")`; the plain ELF is unaffected (same
sha256 as the pre-instrumentation build).

zkPDF cycles are reused from `results/derived/c2-breakdown.csv`; zkPDF ELF sha256 (from
`results/raw/c2/c2-runs.csv.gz`): stock `2b028f172607c646d0b5508306fcf648f9d07fd113aaca0586b9f1aa91d0e8c7`,
opt `938730bb1bb8f93cc2bba718ac49ae8bc3f8563e80bb9232582f102d1338f73e`.

## H3′ Phase 2 artifacts (after the F1 merge, `ed1a9af`)

Rebuilt after merging `exp/spdf-f1-agl` (AGL suffix rule + U+FFFD). Phase-1 values above are kept
for traceability; Phase-2 raw rows are keyed by the sha256 values below.

| Artifact | sha256 | Notes |
|---|---|---|
| `spdf/elf/spdf-guest` (plain, headline cycles) | `50e0f1def1882e691e6021d9bc0a817685e9abfa28d037ec2702793bd7d434db` | 1,817,068 bytes; default features |
| `spdf/elf/spdf-guest-prof` (profile) | `5c0c7100bca62d821120938d0a1254ea04375fc4e7399c620b926616dfafea92` | 1,784,440 bytes; `--features profile` |
| `spdf/target/release/spdf` (host executor CLI) | `4e81723b8ed304a37928ccf39cf4eb661b777a2dc69a48b45d255f5adcf120fc` | `-p spdf-native --features sp1` |
| `spdf/target/debug/spdf` (native verifier) | `4009b26016adbe0f11dbb6b2d2dd6c4a484c6669680e921d11ada52c306772bd` | R-native/R-native-diag binary |

The plain ELF sha256 equals the F1 report's guest ELF (`logs/spdf-f1-agl-report.md`).
