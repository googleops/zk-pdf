# C2 — cycle profile over D1/D2 and the cost model

Task: `tasks/c2-cost-model.md`, branch `exp/c2-cost-model`. All cycles are execute-only SP1 runs of
zkPDF at commit `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18`, measured with the E3 profiler build
(`profiler.patch`) in two variants reused read-only from the P1 worktree:

| build | tree | what it is |
|---|---|---|
| `stock` | `vendor/zkpdf-e3` | zkPDF + profiler markers (no precompiles) |
| `opt` | `vendor/zkpdf-opt-e3` | same + `zkpdf-opt.patch` (SP1 SHA-256/RSA precompiles) |

Cycles are load-independent; wall times are labelled `pilot` per AGENTS rule 5. The host is shared
with other agents.

## Inputs

- **D1**: stratified 300-config sample (`data/manifests/c2-d1-sample.csv`) of the 3,240-config D1
  grid. Strata = producer × compression × key (24 strata, 12–13 each), seeded SHA-256 rank inside
  each stratum, deterministic coverage repair; every level of pages, producer, fonts, images,
  compression, key and updates is present (counts in
  `results/derived/c2-d1-sample-coverage.csv`). Seed 20261128.
- **D2**: all genuine documents in `data/manifests/d2.csv`. The manifest has 198 collection rows
  but only **171 unique sha256** files; `data/manifests/c2-d2-docs.csv` is the deduplicated list.
- **Claims**: `zkpdf-native-tools` (P1's host build of zkPDF's own extractor/verifier) picks the
  first ≥16-character printable run on the first non-empty page of each document, records its exact
  offset, and classifies rejects. `data/manifests/c2-claims.csv`.

## Method

1. `sample.py` → D1 sample manifest.
2. `native_claims.py` → claim per document + reject class. Documents zkPDF cannot process are
   excluded from profiling and counted in E7e usability.
3. `c2_run.py` → execute-only profiled runs, stock and opt, 1 rep; 2 reps on 10 selected documents
   (5 D1 + 5 D2) to confirm cycle determinism. Runs launch at most 8 at a time and only when
   `MemAvailable >= 16 GiB + 3 GiB × running jobs`; `--timeout 900` gives every execute a 15-minute
   budget. A document whose run hits the budget gets reject class `host_timeout` (no cycles),
   is counted in E7e usability, and is not retried. Region cycles come from
   `cycle-tracker-report` lines; category attribution is the E3 definition (nested regions
   subtracted). Raw rows: `results/raw/c2/c2-runs.csv` (long schema, AGENTS rule 2) + per-run
   stdout/stderr/time/load in `results/raw/c2/logs/`. The uncompressed CSV is ~54 MB
   (every row repeats the full metadata) and the logs ~13 MB, so the committed evidence is
   `results/raw/c2/c2-runs.csv.gz` and `results/raw/c2/logs.tar.gz` (~1.5 MB together), with
   sha256 in `results/raw/c2/README.md`. Uncompressed copies stay in the worktree and are
   git-ignored; `archive_raw.py` regenerates the archives.
4. `c2_analyze.py` → breakdown, cost model, H1′ crossover, usability, plots.

## Cost model

Per build, on D1 only (300 docs; valid-claim runs):

- **total** and **total_portable** (no producer dummies, so the D2 check is not extrapolating
  unseen producer levels) as direct linear models of file bytes, signed bytes, SHA blocks, object
  and stream counts, pages, content-stream compressed/inflated bytes, revision count, hash
  algorithm and RSA key class (plus producer in `total`);
- **per-category** models: hash (cycles per SHA block by algorithm), parse (per signed byte, per
  object, per stream, per page), RSA (per key class), inflate (per inflated byte), text, commit,
  I/O (per file byte). The **additive** model sums the category predictions.
- OLS (analytic 95% CIs) and Huber IRLS (c=1.345; percentile-bootstrap CIs), 80/20 split and
  5-fold CV, held-out MAPE and R². D2 is never used for fitting; D2 metrics are unweighted and
  publisher-weighted (`d2_weight_publisher`).

## D2-corpus-specific model (no zkVM)

`c2_d2_model.py` fits a D2-only log-log model on the existing raw runs and manifests (no execute
job). It adds text-volume features from the already-written native extractor page texts and logs
the missing font/CMap features as gaps instead of regenerating them. Outputs:
`results/derived/c2-d2-features.csv`, `c2-d2-feature-gaps.csv`, `c2-d2-cmap-gap.csv`,
`c2-d2-model-metrics.csv`, `c2-d2-model-coefficients.csv`, `c2-d2-model-predictions.csv`,
`c2-d2-model.md`, `c2-d2-pred-vs-actual.png`. Random CV full-feature MAPE is 9.0–11.5% vs the
50.7–56.8% D1-transfer baseline; leave-one-producer-out remains 49–252%, so the model is
corpus-specific. Addendum in `logs/c2-report.md`.

## Reproduce

```bash
source /home/andrew/bzd-wt/exp-p1-toolchain-zkpdf-baseline/experiments/p1-zkpdf-baseline/env.sh
PY=~/miniconda3/envs/myenv/bin/python
$PY experiments/c2/sample.py
$PY experiments/c2/native_claims.py --workers 8
$PY experiments/c2/c2_run.py --workers 3            # resumable
$PY experiments/c2/c2_run.py --reps 2 --workers 2 --docs <10 ids>
$PY experiments/c2/c2_analyze.py
```

## Outputs

- `results/raw/c2/c2-runs.csv`, `results/raw/c2/logs/`, `results/raw/c2/native-claims.jsonl`
- `results/derived/c2-breakdown.csv`, `c2-determinism.csv`, `c2-usability.csv/.md`,
  `c2-model-coefficients.csv`, `c2-model-metrics.csv`, `c2-model-predictions.csv`, `c2-model.md`,
  `c2-h1p-bins.csv`, `c2-h1p-crossover.csv`, `c2-h1p.md`, `c2-pred-vs-actual.png`,
  `c2-h1p-crossover.png`, `c2-breakdown.png`, `c2-stock-vs-opt.csv/.md`,
  `c2-public-values.csv`, `c2-category-shares.csv`, `c2-external-coverage.csv`,
  `c2-external-category-errors.csv`, `c2-d2-only-cv.csv`, `c2-d1-sample-coverage.csv`;
  raw archives `c2-runs.csv.gz`, `c2-determinism-runs.csv.gz`, `logs.tar.gz` and the CSV audit
  `csv-audit.txt`
- Report: `logs/c2-report.md`
