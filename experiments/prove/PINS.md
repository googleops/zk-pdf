# PINS — prove-quiet (H4): prover builds, toolchain, artifacts, data

Everything below was produced in this worktree on 2026-11-29. User space only; no shared
toolchain was changed. `SP1_PROVER=cpu` in every run; no network prover.

## Host and toolchain

Host: AMD Ryzen Threadripper 3960X (24C/48T), 125 GiB RAM, Ubuntu 24.04.2, kernel
7.0.0-38-generic. Same environment as `experiments/c2/PINS.md` (P1 `env.sh`): conda `p1-build`,
rustup 1.87.0 for host builds, SP1 v5.0.0 (`cargo-prove sp1 (38f0f14)`), zkVM rustc 1.85.0-dev.
Locked versions: `spdf/Cargo.lock` and the zkPDF copy's `circuits/Cargo.lock` (both resolved from
the committed lockfiles; `sp1-sdk` 5.0.4, `sp1-zkvm` 5.0.0, `sp1-core-executor` 5.0.0).

## SPDF (plain, F1 fix)

| Item | Value |
|---|---|
| source | `main` merged into this branch at `f4f6d30` (plain guest re-built after the merge; still `50e0f1de…`) |
| guest ELF | `spdf/elf/spdf-guest`, 1,817,068 B, sha256 `50e0f1def1882e691e6021d9bc0a817685e9abfa28d037ec2702793bd7d434db` |
| guest build | `cd spdf/spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf` (16 s) |
| host binary | `spdf/target/release/spdf`, 43,808,200 B, sha256 `d9b8ddcc87b05953697bbc0b64122428f3ee50e17eb2d82d44f505de405ca2ad` |
| host build | `cd spdf && cargo build --release -p spdf-native --features sp1` |
| proof command | `spdf prove --pdf … --claim substring --text … --page <C2 page+1> --lint strict --hash-policy legacy-sha1 --elf spdf/elf/spdf-guest` |

`spdf prove` was added next to `spdf execute`: it reuses `build_request`, runs the guest once for
the cycle count, proves with `ProverClient::builder().cpu().build()` +
`client.prove(&pk, &stdin).compressed().run()`, verifies, and prints one JSON object
`{cycles, prove_s, verify_s, proof_bytes}` (`proof_bytes` = `bincode::serialize(&proof).len()`).

## zkPDF-opt without profiler markers

C2 recorded only the profiler-instrumented opt ELF `938730bb…`; no pristine opt ELF was recorded in
C2, so the opt build was rebuilt here from the P1 pristine-opt source (no `profiler.patch`), in a
worktree copy under `experiments/prove/vendor/zkpdf-opt/` (git-ignored, `experiments/*/vendor/`).

| Item | Value |
|---|---|
| upstream | `https://github.com/privacy-ethereum/zkpdf`, commit `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18` |
| patch | `experiments/p1-zkpdf-baseline/zkpdf-opt.patch`, sha256 `b950db8f8c03931dcef1f6a92e621ef36d1f5f0d935666748e49e047fa1f90e3` (sha2 0.10.9 → `0b1945ee`, rsa 0.9.6 → `ecd3092f`; workspace-root `[patch.crates-io]`) |
| profiler | none (no `profiler.patch`; guest has no `cycle-tracker-report` markers) |
| guest ELF | `circuits/target/elf-compilation/riscv32im-succinct-zkvm-elf/release/zkpdf-program`, 1,259,192 B, sha256 `2be084fa19acd62474ea69c3091d76ed9a68269664e85a17076dcaedc01177b0` |
| host binary | `circuits/target/release/zkpdf`, 47,348,568 B, sha256 `51167aa7210c0815f84e8bc11b2d2e36c95cb803a260f195c9439eea4b2fd8b6` |
| host build | `cd experiments/prove/vendor/zkpdf-opt/circuits && cargo build --release --locked --bin zkpdf` |
| host change | `script/src/bin/main.rs`: `--prove` now requests `.compressed()` and, with `--json`, prints `{cycles, prove_s, verify_s, proof_bytes}`; it executes once before proving for the cycle count. Guest logic and ELF are unchanged by this host change. |

Comparison pins from earlier work (same sources, different build directories):

| build | guest ELF sha256 |
|---|---|
| P1 pristine opt (`vendor/zkpdf-opt`, P1 PINS) | `78f9e6670a6b6c70d8916dc3c6273e5cb2f7b3a03a8ef8a4ed0f60a0ad4c3a99` |
| C2 opt + profiler (`vendor/zkpdf-opt-e3`, P1 PINS) | `938730bb1bb8f93cc2bba718ac49ae8bc3f8563e80bb9232582f102d1338f73e` |

The rebuilt ELF differs in bytes from P1's pristine-opt ELF (source-path/build-directory dependence
of the guest binary); its cycles differ from P1's pristine-opt ELF by −257 and −342 on the two
documents below.

### Cycle check (Phase P step 2; expected equality with C2 `cycles_total`)

C2's `cycles_total` for `build = opt` is from the profiler-instrumented ELF (markers add cycles).

| doc | rebuild (no markers) | P1 pristine opt `78f9e667` | C2 opt (profiler) `cycles_total_opt` | equal? | diff (rebuild − C2) |
|---|---:|---:|---:|---|---:|
| `p1_chromium_std14_i0_flate_rsa2048-sha256_u0` | 4,508,118 | 4,508,375 | 4,532,321 | **no** | −24,203 |
| `p1_latex_std14_i0_flate_rsa2048-sha256_u3` | 3,829,417 | 3,829,759 | 3,848,359 | **no** | −18,942 |

Control: rerunning C2's own profiler-instrumented ELF (`938730bb…`, shared `vendor/zkpdf-opt-e3`
binary) on the same two documents gives exactly 4,532,321 and 3,848,359 cycles, i.e. it reproduces
C2's `cycles_total_opt` bit for bit. The no-marker rebuild is therefore the same guest logic minus
the cycle-tracker markers, and the deltas above are the marker overhead.

Verdict: **fail** (equality does not hold; the delta is the profiler-marker overhead of C2's opt
build).

## Data pins

| Artifact | sha256 |
|---|---|
| `data/manifests/c2-d1-sample.csv` | `b8c13b6be720d9f0dc804de6754d3b3471e0921d80824e3ba4c40299af0ff0e1` |
| `results/raw/c2/native-claims.jsonl` | `9417b595330d9a7cf95c7a3bf447067da9aa24186177582088162eb683398693` |

Document bytes are resolved from the `path` field of `native-claims.jsonl` and checked against the
row's `sha256` before every prove. The smoke document is the smallest row of
`c2-d1-sample.csv`: `p1_chromium_std14_i0_flate_rsa2048-sha256_u0` (13,071 B, sha256
`41a9afa4dcba4e5d5d96fe84a6743ea2802f8ea6edf7d069251f5e5ac45d79f1`).
