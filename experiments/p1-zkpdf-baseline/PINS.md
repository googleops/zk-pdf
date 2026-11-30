# PINS — Task P1 (toolchain + zkPDF baseline)

All versions below were read from the installed tools on 2026-11-28 (commands in backticks).
Everything is installed in user space; no `sudo`, no shell rc file was modified
(`~/.bashrc`, `~/.profile`, `~/.zshrc` keep their 2026-08-26 mtime). Source `env.sh` to use them.

## Host ("H-ws" profile)

| Item | Value |
|---|---|
| hostname | `mtlfk-Aplha` |
| CPU | AMD Ryzen Threadripper 3960X 24-Core Processor (24 cores / 48 threads, `nproc` = 48) |
| RAM | 125 GiB (`free -g` total) |
| OS | Ubuntu 24.04.2 LTS, kernel 7.0.0-38-generic, x86_64 |
| System tools present | binutils 2.42 (`ld`, `as`, `ar`), `pkg-config`, libc6 dev headers, LLVM/clang 18 runtime libs (`/usr/lib/llvm-18/lib/libclang.so.1`) |
| System tools **absent** | `cc`/`gcc`/`clang`, `make`, `cmake`, `go`, `protoc` → provided by the conda env below |
| Docker | client 29.6.1 present, daemon socket not accessible to this user (`permission denied`), no sudo → **unused** |

## Pins

| Component | Version | Evidence / source |
|---|---|---|
| rustup | 1.29.3 (edbc831ce 2026-11-02) | `rustup --version`; installer `https://sh.rustup.rs` downloaded and run with `-y --no-modify-path --default-toolchain stable --profile minimal -c rust-src -c rustfmt -c clippy` |
| Rust (default, stable) | rustc 1.100.1 (20ddd0171 2026-11-25), cargo 1.100.1 (3acc79c0c 2026-11-05) | `rustc -vV` |
| Rust (host build of zkPDF `circuits/`) | rustc 1.87.0 (17067e9ac6d7ecb70e50f92c1944e545188d2359) | pinned by zkPDF `circuits/rust-toolchain`; auto-installed by rustup |
| SP1 CLI | `cargo-prove sp1 (38f0f14 2025-06-02T17:48:38.584704059Z)` = release **v5.0.0** | `sp1up -v 5.0.0`; `cargo prove --version` |
| SP1 zkVM Rust toolchain (`succinct`) | rustc 1.85.0-dev, installed by `cargo prove install-toolchain` | `rustc +succinct -vV`, `rustup toolchain list` |
| SP1 crates (zkPDF `circuits/Cargo.lock`, used unchanged) | sp1-sdk 5.0.4, sp1-zkvm 5.0.0, sp1-prover 5.0.1, sp1-core-executor 5.0.0, sp1-build 5.0.0, sp1-recursion-gnark-ffi 5.0.0 | `grep -A1 'name = "sp1' circuits/Cargo.lock` |
| sp1up script | sha256 `55d4f6ef8e79e04a7ccd064f75c6a6b44a1694b21cd41aa8e7d0d53eb880a71d` | `https://raw.githubusercontent.com/succinctlabs/sp1/main/sp1up/sp1up` (the official installer `https://sp1up.succinct.xyz` only downloads this file and appends to `~/.bashrc`; the download step was replicated by hand to avoid the rc edit) |
| cargo-prove binary | sha256 `ccdcd2c3e9b51a487274dc3a485942dcef106e17665cc74b431c9bf09da40e17` | from `https://github.com/succinctlabs/sp1/releases/download/v5.0.0/cargo_prove_v5.0.0_linux_amd64.tar.gz` |
| conda env `p1-build` | exact package list (URL + sha256 per package) in [`conda-p1-build.explicit.txt`](conda-p1-build.explicit.txt); key packages: gcc/g++ 14.4.0 (conda-forge `gcc_linux-64`), binutils 2.46.1, make 4.4.1, cmake 4.5.1, pkg-config 0.29.2, go 1.24.13, sysroot 2.39 | `conda list -n p1-build --explicit` |
| Go | 1.24.13 (`go version go1.24.13 linux/amd64`), `GOTOOLCHAIN=local` | needed by `sp1-recursion-gnark-ffi`'s build script (`go build -buildmode=c-archive`; its `go.mod` says `go 1.22.0`) |
| libclang (for `bindgen` 0.70.1) | LLVM 18, `/usr/lib/llvm-18/lib/libclang.so.1` (`LIBCLANG_PATH`) | system package, read-only |
| Noir / nargo | nargo 1.0.0, noirc 1.0.0+275d3ab1a5c916c6ea73e8d6b943f685f574500c (git 275d3ab1, not dirty) | `noirup --version 1.0.0`; `nargo --version` |
| noirup script | sha256 `b37012eb25a0c44f…` (first 16 hex) | `https://github.com/noir-lang/noirup/releases/latest/download/noirup` |
| Barretenberg `bb` | 6.0.0 (resolved by `bbup` from `bb-versions.json` for noir 1.0.0), binary sha256 `97242cb29cab39f22f001dfd9d7fa5937d414fd0ae326b000759ffb7a4544f31` | `bbup --no-modify-path`; `bb --version` |
| GNU time | `/usr/bin/time` (`time (GNU Time) UNKNOWN` banner; Ubuntu 24.04 package) | used with `-v` |

Noir and `bb` are not used by any P1 measurement; they are installed only to record versions.

## zkPDF

| Item | Value |
|---|---|
| Repository | `https://github.com/privacy-ethereum/zkpdf` (cloned into `vendor/zkpdf`, git-ignored) |
| Commit | `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18` (2026-05-15, "Merge pull request #23 from minimalsm/fix/nextjs-cve-2026-44578") |
| SP1 version required | **v5.0.0**: `circuits/program/Cargo.toml` and `circuits/script/Cargo.toml` pin `sp1-zkvm = "5.0.0"`, `sp1-sdk = "5.0.0"`, `sp1-build = "5.0.0"`; `circuits/Cargo.lock` resolves sp1-sdk 5.0.4 / sp1-prover 5.0.1 / sp1-zkvm 5.0.0 |
| Rust required | `circuits/rust-toolchain` → `channel = "1.87.0"` |
| Build | `cd vendor/zkpdf/circuits && cargo build --release` (host 1.87.0; guest built by `cargo-prove` v5.0.0 with the `succinct` toolchain) |
| Shipped sample PDFs (`pdf-utils/sample-pdfs/`, sha256) | `digitally_signed.pdf` 272,318 B `7f83df32b19c0ccc5b5244bc3277e61e22e6d61e5de5370311151895b18970c4`; `GST-certificate.pdf` 147,928 B `aa27767bf3ce42f3373928cb658d7b88968ab56e4fe3de5f8e58456e73b88f0c`; `pades_signed.pdf` 279,107 B `b46f638c1e19c2a90f47190691bf9bdc10632ff9569fe6d22e20fd3d0f909fee`; `ecdsa256_signed.pdf` 9,197 B `e0311f807d9a4a9bdf6316254572c9f54e2b3d0bd8c9041c43bae20931ebe0bd`; `ecdsa384_signed.pdf` 9,197 B `a0115602803ab011809801c5d3a2882f7d578207bc3bafd59e9448a6b7bc72a9`; `ecdsa512_signed.pdf` 69,468 B `c698d012be47b9e2f81a526bde375cf2e4ea79708d6b99b1b3b7620406ad51e9` |
| Documented but **not shipped** | the "PAN Card from DigiLocker" (104 KiB) benchmarked in `docs/src/proving.md` lives in the git-ignored `/samples-private` → not reproducible |

### Build observations at this commit

- `cargo build` prints `warning: patch for the non root package will be ignored, specify patch at the workspace root` for the `[patch.crates-io] sha2-v0-10-8 = …sp1-patches/RustCrypto-hashes` entry in `circuits/program/Cargo.toml`. The workspace root (`circuits/Cargo.toml`) has no `[patch]` section, so the guest program links the unpatched crates.io `sha2 0.10.9` and does **not** call the SP1 SHA-256 precompile.
- `program/Cargo.lock` and `script/Cargo.lock` are stale leftovers (sp1 1.1.0) and are not used by the workspace build.

### Deviations from the pristine tree (all labelled in the raw configs)

| Tree | Change | Scope |
|---|---|---|
| `vendor/zkpdf-e2-native` | `e2-native-gnark.patch`: `sp1-sdk = { version = "5.0.0", features = ["native-gnark"] }` in `circuits/script/Cargo.toml` | **prover/host side only** — the guest program, its ELF and the verifying key are identical to the pristine build; needed because the default SP1 5.0.x wrap shells out to Docker (`sp1-recursion-gnark-ffi` without its `native` feature panics `Failed to run \`docker info\``) and Docker is not reachable for this user |
| `vendor/zkpdf-e3` | `profiler.patch`: `cycle-tracker-report-*` markers per phase (guest only, `target_os = "zkvm"`), plus host printing of the per-region report | experiment E3 only; the pristine tree is untouched and E3 also measures the pristine build |

Toolchain additions these builds needed (recorded because the host lacks them): conda-forge
`gcc_linux-64 14.4.0` as the linker/C compiler, `go 1.24.13` for `sp1-recursion-gnark-ffi`'s Go
library, and `BINDGEN_EXTRA_CLANG_ARGS=-I$CONDA_PREFIX/lib/gcc/x86_64-conda-linux-gnu/14.4.0/include`
because the system libclang 18 ships without builtin headers (`stddef.h`). The v5.0.0 Groth16
circuit artifact (3,025,985,400 B, tarball sha256 `6cbc2c155c41001e81efd81119bd3d4f32313fcd3184df383d50225315b73104`)
is installed in `~/.sp1/circuits/groth16/v5.0.0` by `fetch_groth16_artifact.sh` (32 resumable range
parts) so the prover does not spend ~4 h downloading it inside a measured run.

### Guest ELF and circuit artifact sha256 (toolchain rule)

| artifact | sha256 | built / obtained |
|---|---|---|
| guest ELF, pristine tree (`vendor/zkpdf/circuits/target/elf-compilation/riscv32im-succinct-zkvm-elf/release/zkpdf-program`, 1,262,252 B) | `d6d15363a8cfeacd2ef8d6774e8a9d7a77175948ae81b04a17185a21f466d707` | 2026-11-28 18:12 local (before the 21:00-21:47 `~/.sp1` v6 swap; unchanged since) |
| guest ELF, E3 profiler tree (1,263,108 B) | `2b028f172607c646d0b5508306fcf648f9d07fd113aaca0586b9f1aa91d0e8c7` | 2026-11-28 20:13 local (profiler.patch) |
| guest ELF, native-gnark tree | `d6d15363a8cfeacd2ef8d6774e8a9d7a77175948ae81b04a17185a21f466d707` (pinned copy of the pristine ELF; the tree's own rebuild produced a different ELF, so the pristine bytes were copied in and `evm` relinked with `SP1_SKIP_PROGRAM_BUILD=true`) | 2026-11-28 21:52 local |
| Groth16 circuit `groth16_pk.bin` (2,896,559,399 B) | `2e287f249dd7f7d355cab08083a63daca4d0aa5d660b5f3ecebb102b7f21a7db` | from the v5.0.0 tarball above |
| Groth16 circuit `groth16_circuit.bin` (1,182,847,483 B) | `d5be4ba308f43e7541b0129c1d161d82029f471d434d1596e83edb046317e236` | idem |
| Groth16 circuit `groth16_vk.bin` (396 B) | `a4594c59bbc142f3b81c3ecb7f50a7c34bc9af7c4c444b5d48b795427e285913` | idem |
| Groth16 circuit `constraints.json` (172,588,752 B) | `3b433dcf04c10a6c5b03e6610d6e3fc40acefe3c016497418965324a5c89f228` | idem |
| Groth16 circuit `groth16_witness.json` (823,088 B) | `f7f24d7268f03a142f904bb3274f403850a22a4270a1aaccee7570afb8c0d60d` | idem |

Every results row's `config` carries `elf_sha256`. Rows written before this rule (four core runs of
2026-11-28 13:59-14:10 UTC) were backfilled by `backfill_elf_sha.py`; the pristine ELF's mtime
(18:12 local) proves it was the binary those runs embedded. Shared `~/.sp1` was temporarily
replaced with v6 by another agent between 21:00 and 21:47 local; this worktree rebuilt nothing in
that window (`zkpdf`/`evm` binaries and both guest ELFs predate it or were relinked at 21:52 with
`SP1_SKIP_PROGRAM_BUILD=true`), and `cargo prove --version` is still v5.0.0 (`38f0f14`).

### zkPDF-opt: SP1 v5 precompile patches (mid-course review §3.1)

`zkpdf-opt.patch` (against dd6f3ac, applied at the *workspace root* `circuits/Cargo.toml`, because
zkPDF's own `[patch.crates-io]` in `program/Cargo.toml` is ignored by Cargo):

| crate | patch source | resolved commit | note |
|---|---|---|---|
| sha2 0.10.9 | `sp1-patches/RustCrypto-hashes`, tag `patch-sha2-0.10.9-sp1-4.0.0` | `0b1945eea7d9a776fd6e50ffd5fc51f0c5e6f155` | `sha256_compress`/`sha256_extend` syscalls, cfg-gated on `target_os="zkvm", target_vendor="succinct", target_arch="riscv32"`; there is no sp1-5.0.0 tag for sha2, the 4.0.0 hook uses syscalls that exist unchanged in v5 |
| rsa 0.9.6 | `sp1-patches/RustCrypto-RSA`, tag `patch-0.9.6-sp1-5.0.0` | `ecd3092f39acbf69752bbb009a52340c0fdf470c` | patched `rsa_encrypt` modpow for e=65537 over `U2048` via `syscall_u256x2048_mul`; `sp1-lib = "5.0.0"`; requires `cargo update -p rsa --precise 0.9.6` because the pristine lock pins 0.9.8 and Cargo keeps the higher version when the patch declares a lower one |
| sha1 0.10.6 | **no SP1 v5 patch exists** (`sp1-patches/RustCrypto-hashes` has sha2/sha3 patch tags only) | - | SHA-1 documents keep the software path; recorded as a finding |
| crypto-bigint 0.5.5 | not used: zkPDF's RSA path is `rsa 0.9` -> `num-bigint-dig`, and the RSA patch replaces the modpow itself | - | - |

Guest logic is unchanged; `zkpdf-opt.patch` touches only `circuits/Cargo.toml` and
`circuits/Cargo.lock` (+48/-5). Public values are identical to stock on all 19 valid documents
(E3 `public_values_match`), and the opt build's execute output for digitally_signed/GST/pades was
compared line by line with the pristine build.

| build | guest ELF sha256 | note |
|---|---|---|
| zkPDF-opt (`vendor/zkpdf-opt`) | `78f9e6670a6b6c70d8916dc3c6273e5cb2f7b3a03a8ef8a4ed0f60a0ad4c3a99` | zkpdf-opt.patch only |
| zkPDF-opt + profiler (`vendor/zkpdf-opt-e3`) | `938730bb1bb8f93cc2bba718ac49ae8bc3f8563e80bb9232582f102d1338f73e` | zkpdf-opt.patch + profiler.patch (E3 regions) |

### Extractor limitations found while building the E3 pilot PDFs (zkPDF dd6f3ac)

- A stream `/Filter` **array** with more than one entry is rejected (`Multiple filters not
  supported`): reportlab's default compressed output uses `[/ASCII85Decode /FlateDecode]`, so a
  validly signed reportlab PDF is rejected by the guest (`guest_ok=0`).
- Text is only collected when `Tf` appears in the same `BT..ET` block as `Tj`/`TJ` (the font is
  reset at every `ET`); reportlab's uncompressed output writes `BT /F1 12 Tf … ET` and separate
  `BT … Tm (..) Tj T* ET` blocks, so it yields **no text** (`substring_matches=0`).
- ECDSA P-521 signatures are unsupported (`Unsupported curve OID`), P-256/P-384 work.
These are why the E3 pilot PDFs are written by a minimal generator (`e3_make_pdfs.py`) that emits
`BT /F1 12 Tf x y Td (line) Tj 0 -18 Td … ET` with a single `/FlateDecode` filter or none.
