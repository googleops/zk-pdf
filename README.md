# SPDF — revision-binding zero-knowledge proofs over legacy-signed PDFs

SPDF is a Rust implementation of the relation defined in the ELTIKOM paper:
it proves a claim about the **signed revision** of a PAdES PDF and never reads
bytes appended after the signature.  The workspace contains a `no_std` core
(`spdf-core`), an SP1 v5 guest (`spdf-guest`), a native verifier with an
untrusted hint builder (`spdf-native`), and acceptance tests (`spdf-tests`).
The repository also contains the measurement harnesses and the committed raw
and derived results used in the paper.

This snapshot corresponds to research-repository commit `a348d4d`, with the
digit-accumulation overflow fix from `72161ed` backported in tag `v1.0.1`.

## Build and test

```sh
cd spdf
cargo build -p spdf-native
cargo test  -p spdf-core -p spdf-tests
```

Rust 1.87.0 is pinned by `spdf/rust-toolchain`.  The SP1 guest is built with
SP1 v5 (`cargo-prove`):

```sh
cd spdf/spdf-guest
cargo prove build --elf-name spdf-guest --output-directory ../elf
cd ..
cargo build --release -p spdf-native --features sp1
```

Guest ELF SHA-256 values built from this repository:

| Tag | Guest ELF SHA-256 |
|---|---|
| `eltikom-v1.0` | `50e0f1def1882e691e6021d9bc0a817685e9abfa28d037ec2702793bd7d434db` |
| `eltikom-v1.0.1` | `7e1e8604ed639fc73d69f635752c9839bc298a513f2912b7c205832759f0899e` |

## Data

The code is self-contained; the corpora are separate deposits.

* **D1** (`corpora/d1-pdfs.tar.zst`): 3,240 synthetic, pyHanko-signed
  transcripts.  Extract to `zk-data/d1/`; the manifest `data/manifests/d1.csv`
  gives each file's SHA-256.  Ground truth is `d1-groundtruth.jsonl`.
* **PKI** (`corpora/pki-certificates.tar.zst`): the test root and issuer
  certificates (`*.pem` only; private keys are not distributed).
* **D2**: not redistributed.  `data/manifests/d2*.csv` contain only source
  URLs and SHA-256 values; download each document from the URL and verify the
  hash before use.
* **D3**: withheld (see below); only `data/manifests/d3*.csv` is included.

Scripts read the canonical store from `ZK_DATA` (default `zk-data/`), the D2
file directory from `D2_FILES` (default `zk-data/d2`), and the D3 item tree
from `ZK_DATA/d3/items`.  No absolute home path is required.

## Reproducing the paper

`paper/gen_numbers.py` checks every numeric macro in `paper/numbers.tex`
against the committed derived/raw results:

```sh
python3 paper/gen_numbers.py          # writes numbers-check.md; 0 mismatches
python3 paper/gen_numbers.py --write  # rewrite numbers.tex from results
```

Figures are generated from the same data by `paper/figures/figures.ipynb`:

```sh
jupyter nbconvert --to notebook --execute --inplace paper/figures/figures.ipynb
```

The producing experiments (all commands run from the repository root) are:

| Paper artifact | Producing data | Regenerate |
|---|---|---|
| Baseline reproduction table (zkPDF, ZK Email, zk-X509, Anon Aadhaar) | `results/raw/e2-zkpdf`, `e3-pilot`; `results/derived/e2-*`, `e3-*` | `experiments/p1-zkpdf-baseline/e2_run.py`; `e3_run.py --reps 3`; `e3_analyze.py`; see `experiments/p1-zkpdf-baseline/PINS.md` |
| Cost breakdown and cost model (Tables; Figures 2–3) | `results/raw/c2`; `results/derived/c2-*` | `python3 experiments/c2/native_claims.py --workers 8`; `c2_run.py --workers 3`; `c2_analyze.py` (see `experiments/c2/README.md`) |
| SPDF gates a–d (Table; Figure 4) | `results/raw/c3`; `results/derived/c3-gate-*` | `python3 experiments/c3-spdf/gates.py a`; `b`; `c`; `d` (see `spdf/README.md`) |
| Lint detection and false-reject rates (Table) | `results/raw/c3-lint`; `results/derived/c3-lint-*` | `python3 experiments/c3-lint/run_lint.py`; `derive_tables.py` |
| Native/guest extraction agreement (Table) | `results/raw/e5`; `results/derived/e5-*` | `python3 experiments/e5/extract_compare.py --jobs 8`; `pack_raw.py`; `gen_agreement.py`; `gen_disagreements.py` (see `experiments/e5/README.md`) |
| zkPDF-family confusion table (Table 4) | `results/raw/e7a`; `results/derived/e7a-confusion.*` | `python3 experiments/e7a/run_native.py --workers 16`; `derive_confusion.py` (see `experiments/e7a/README.md`) |
| Revision-binding matrix (Table; Figure 4) | `results/raw/e7c`; `results/derived/e7c-binding-summary.*` | build harnesses per `experiments/e7c/README.md`; `run_binding.py`; `summarize.py` |
| ISA-1zz prevalence and results (Table) | `results/raw/e7d`; `results/derived/e7d-*` | `python3 experiments/e7d/d2_preconditions.py`; `summarize_isa1zz.py` |
| Usability and variant prevalence (Table) | `results/raw/e7e`; `results/derived/e7e-*` | `python3 experiments/e7e/d2_claims.py`; `run_usable.py`; `summarize_usable.py`; `d2_variant_preconditions.py` |
| Efficiency, regions and usability (Tables; Figures 5–6) | `results/raw/h3`; `results/derived/h3-*` | `python3 experiments/h3/resolve.py`; `native.py`; `pilot.py`; `elf_check.py`; `derive.py` (see `experiments/h3/README.md`) |
| End-to-end proving table | `results/raw/prove`; `results/derived/prove-summary.*` | `python3 experiments/prove/select.py`; `run.py`; `derive.py` (see `experiments/prove/README.md`) |

Wall-clock rows in `results/derived` are labelled `pilot` where the host was
shared; cycle counts are deterministic and load-independent.

## D2 policy

D2 documents are not redistributed.  The manifests contain only the source
URL, publisher metadata, and SHA-256 hashes; users fetch each document from
its publisher and verify the hash.

## D3 embargo

The attack corpus D3 and its generator are withheld until the disclosure
period ends (planned: 28 February 2027); the SHA-256 manifest of every D3
item is included.

## Licence

Code: Apache-2.0 (`LICENSE`).  D1, the manifests, and the derived results:
CC BY 4.0 (`LICENSE-DATA`).  Third-party components: see `NOTICE`.
