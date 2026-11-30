# SPDF — sound zero-knowledge claims over legacy-signed PDFs

Reference implementation of `docs/07-spdf-spec.md` (v0.1). The relation proves a claim about the
**signed revision** `S` only: bytes after `S` (incremental updates, DSS/VRI, signatures) are never
read, so LTV-carrying documents are accepted without an allow-list.

## Workspace

| Crate | What it is |
|---|---|
| `spdf-core` | The proof relation: lexer, strict xref/object resolution, signature recovery (R1–R6), `Text(S,p)`, claims, lint. `no_std + alloc`, no `unsafe`, deterministic. |
| `spdf-native` | Native verifier CLI, plus the execute-only SP1 runner behind feature `sp1`. |
| `spdf-guest` | The SP1 v5 guest: reads `(Statement, Witness)`, runs the same relation, commits `GuestOutput`. |
| `spdf-tests` | Acceptance tests over corpus samples and hand-built fixtures. |

Toolchain: Rust 1.87.0 (`rust-toolchain`), SP1 v5 (pins and ELF sha256 in `PINS.md`).

## Build and run

```sh
cargo build -p spdf-native                       # native verifier (spdf/target/debug/spdf)
cargo test  -p spdf-core -p spdf-tests           # unit + acceptance tests

# Verify a substring claim about page 1 of the signed revision
./target/debug/spdf verify --pdf doc.pdf --claim substring --text "…" --page 1 \
    --hash-policy legacy-sha1 --h-pk auto --json

# Text of the signed revision, and the hint candidates
./target/debug/spdf text  --pdf doc.pdf --page 1
./target/debug/spdf hints --pdf doc.pdf

# Run the SP1 guest and compare its verdict with the native one
(cd spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf)
cargo build --release -p spdf-native --features sp1
./target/release/spdf execute --pdf doc.pdf --claim substring --text "…" --page 1 \
    --hash-policy legacy-sha1 --h-pk auto --json
```

Exit codes: `0` accept, `1` reject (typed code printed as JSON or stderr), `2` usage/I/O error.
Every reject has a stable numeric code (`spdf-core/src/error.rs`), which is what the guest commits.

## Policies

- `--hash-policy legacy-sha1`: SHA-1 signatures (as `adbe.pkcs7.sha1`) verify; the digest is
  labelled, not rejected. `strict` allows SHA-256/384/512 only.
- `--lint off|strict|relaxed` (default `strict`): V1–V7 visibility lint. `strict` rejects text
  under an all-covering opaque annotation, image or fill, white-on-white fill, or degenerate
  `/MediaBox`-escaping text; `relaxed` computes the same flags into `lint_report` but accepts.
- `--page N` or `--page-hidden`: the claim page, or the "some hidden page" form.

## Gates (spec §8)

`experiments/c3-spdf/gates.py a|b|c|d` runs the four acceptance gates and writes raw rows under
`results/raw/c3/` and derived tables under `results/derived/`. Results and the environment are in
`logs/c3-report.md`.
