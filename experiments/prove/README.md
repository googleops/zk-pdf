# prove — H4: compressed proof time and memory in a quiet window

Task: `tasks/prove-quiet.md` (v2). Phase P (prep) is implemented here; Phase Q (measured proofs)
runs only on the orchestrator's prompt. Pins: `PINS.md`.

## Files

| File | Purpose |
|---|---|
| `run.py` | Phase Q procedure: one job at a time, memory/load/process gates, SPDF 3 reps if the first is < 5 min else 1, zkPDF-opt 1 rep, SPDF 60-min / zkPDF-opt 30-min timeout, `/usr/bin/time -v`, resumable `results/raw/prove/runs.csv`; `--max-jobs N` stops after N launched jobs (commit per job) |
| `select.py` | Fixed document selection from `results/derived/h3-efficiency.csv` → `results/raw/prove/selection.csv` |
| `derive.py` | `results/raw/prove/runs.csv` → `results/derived/prove-summary.{csv,md}` |
| `vendor/zkpdf-opt/` | git-ignored copy of the pristine zkPDF + `zkpdf-opt.patch` tree (no profiler markers); guest ELF sha256 in `PINS.md` |

## Build

```bash
source experiments/p1-zkpdf-baseline/env.sh
cd spdf/spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf
cd .. && cargo build --release -p spdf-native --features sp1

cd experiments/prove/vendor/zkpdf-opt/circuits
cargo build --release --locked --bin zkpdf
```

## Phase P smoke (one compressed proof + verify per system, smallest D1 sample document)

```bash
source experiments/p1-zkpdf-baseline/env.sh
python3 experiments/prove/run.py --selection results/raw/prove/smoke-selection.csv \
    --smoke --min-mem-gib 60
```

Rows land in `results/raw/prove/runs.csv` with `timing_class = smoke`; they are not results.

## Phase Q (on prompt only)

```bash
source experiments/p1-zkpdf-baseline/env.sh
python3 experiments/prove/select.py --out results/raw/prove/selection.csv
python3 experiments/prove/run.py --selection results/raw/prove/selection.csv --skip-role stress
# gates: 100 GiB, loadavg<2, no omp/cargo/spdf/zkpdf
python3 experiments/prove/derive.py
```

Selection must be written before proving anything. A row counts as `timing_class = paper` only if
every gate passed at both start and end; otherwise it is `pilot`.
