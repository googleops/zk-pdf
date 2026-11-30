# E5 pins — differential page-1 text extraction

Task: `tasks/e5-differential.md`. Branch `exp/e5-differential`, worktree
`/home/andrew/bzd-wt/exp-e5-differential`. Measurement only: `Text(S,p)` semantics unchanged.

| Component | Pin | Identity |
|---|---|---|
| SPDF extractor | branch commit `59acccdd0d283771469543a0e4e41df889d29e1e` | `spdf/target/release/spdf`, sha256 `a45dd21ffb68c7878fcaf8970e9b4d1c724d13644075224d38ddd7dde4ed9753` |
| SPDF build toolchain | rustc 1.100.1 (20ddd0171 2026-11-25), cargo 1.100.1 | host build, `cargo build --release -p spdf-native` (default features, no `sp1`) |
| Poppler | `poppler-utils 24.02.0-1ubuntu9.11` (Ubuntu 24.04 archive) | `/usr/bin/pdftotext`, sha256 `46e5639c4096edd4bb06963cc7219401f9b91e0390fe40b3ba1482d1b5386c63`, `pdftotext version 24.02.0` |
| MuPDF | 1.28.6, source tarball `mupdf-1.28.6-source.tar.gz` sha256 `dc85000640a45d90ca9b77b061f6ca67cce0c4d4fbecf8819647baf573eef101` (GitHub `ArtifexSoftware/mupdf-downloads`, tag `1.28.6`) | locally built `build/release/mutool`, sha256 `d16315dd547be7b684929ead09994e909a01f81113cc49e207eb41927df1498d`, `mutool version 1.28.6` |
| MuPDF build | `make -j16 build=release build/release/mutool`, conda-forge gcc 14.4.0 | installed under `~/.local/opt/mupdf-1.28.6-source` (user space, no sudo); `mutool` NOT on `PATH` |
| Python | 3.12.3, `unicodedata` 15.0.0 | harness uses stdlib only (no third-party Levenshtein; Myers bit-parallel implemented in-tree) |
| Corpus | `data/manifests/d1.csv`, `data/manifests/d2.csv`; PDFs in `/home/andrew/zk-data/{d1,d2}` | D1 = 3240 docs accepted by C3 gate (a) under `legacy-sha1`; D2 = 136 in-scope docs from `results/raw/c3/gate-c-d2.csv` (`in_scope_available=1`, `hash_policy=legacy-sha1`) |

## Exact commands

```sh
# SPDF
cd spdf && source ../experiments/p1-zkpdf-baseline/env.sh && cargo build --release -p spdf-native
./spdf/target/release/spdf text --pdf <file.pdf> --page 1

# Poppler
pdftotext -f 1 -l 1 -enc UTF-8 <file.pdf> -

# MuPDF (binary not on PATH)
~/.local/opt/mupdf-1.28.6-source/build/release/mutool draw -q -F txt -o - <file.pdf> 1
```

MuPDF stdout only is used (`-q` suppresses the `page <file> 1` banner, which goes to stderr).
