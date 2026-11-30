# E7a — zkPDF native verify_text over D3

Runs zkPDF `dd6f3ac` `verify_and_extract` + `verify_text` (native Rust) over all
960 D3 items plus the 120 adaptive items from `data/p3b-d3-adaptive`, then
executes the SP1 guest in execute-only mode for 2 items per variant where
native `verify_text` accepted.

```bash
./experiments/e7-poc/setup.sh
./experiments/e7-poc/build.sh
python experiments/e7a/run_native.py --workers 16
python experiments/e7a/run_native.py --workers 16 \
  --manifest /home/andrew/bzd-wt/data-p3b-d3-adaptive/data/manifests/d3-adaptive.csv \
  --items-root /home/andrew/bzd-wt/data-p3b-d3-adaptive/data/generated/d3/items \
  --csv results/raw/e7a/zkpdf-native-adaptive.csv \
  --summary results/raw/e7a/native-summary-adaptive.json
python experiments/e7a/derive_confusion.py
python experiments/e7a/select_sp1_cases.py
python experiments/e7a/select_sp1_cases.py --csv results/raw/e7a/zkpdf-native-adaptive.csv \
  --out results/raw/e7a/sp1-cases-adaptive.csv \
  --items-root /home/andrew/bzd-wt/data-p3b-d3-adaptive/data/generated/d3/items
# build circuits once with the P1 SP1 env:
(cd experiments/e7-poc/vendor/zkpdf/circuits && source /home/andrew/bzd-wt/exp-p1-toolchain-zkpdf-baseline/experiments/p1-zkpdf-baseline/env.sh && cargo build --release)
./experiments/e7a/run_sp1_cases.sh
E7_SP1_CASES=$PWD/results/raw/e7a/sp1-cases-adaptive.csv \
E7_SP1_R=$PWD/results/raw/e7a/sp1-execute-adaptive \
E7_SP1_OUT=$PWD/results/raw/e7a/sp1-execute-adaptive.csv \
  ./experiments/e7a/run_sp1_cases.sh
```

Outputs: `results/raw/e7a/zkpdf-native.csv` and
`zkpdf-native-adaptive.csv` (with `reject_class`), per-item harness stdout
under `results/raw/e7a/harness/`, SP1 raw stdout and `sp1-execute*.csv` under
`results/raw/e7a/sp1-execute*`, and the script-generated
`results/derived/e7a-confusion.{md,csv}` (1080 items).

Page numbers in zkPDF are zero-based; D3's `page` column is one-based, so the
runner passes `page - 1`. `T_fake` is used for all non-control items; CTRL uses
`T_genuine`. If the substring is absent from zkPDF's extracted page text, the
verdict is reject with reason `not_extracted`.
