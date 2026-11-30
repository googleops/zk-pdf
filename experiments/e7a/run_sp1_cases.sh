#!/usr/bin/env bash
# Execute-only SP1 confirmation for the E7a native-accepted subset.
# Requires the P1 SP1 toolchain and a built circuits/target/release/zkpdf.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
P1_ENV=${E7_P1_ENV:-$ROOT/experiments/p1-zkpdf-baseline/env.sh}
BIN="$ROOT/experiments/e7-poc/vendor/zkpdf/circuits/target/release/zkpdf"
CASES=${E7_SP1_CASES:-$ROOT/results/raw/e7a/sp1-cases.csv}
R=${E7_SP1_R:-$ROOT/results/raw/e7a/sp1-execute}
mkdir -p "$R"
. "$P1_ENV"
[ -x "$BIN" ] || { echo "missing $BIN" >&2; exit 1; }
export SP1_PROVER=cpu
{
  echo "timestamp=$(date -u +%FT%TZ)"
  echo "git_commit=$(git -C "$ROOT" rev-parse HEAD)"
  echo "zkpdf_commit=$(git -C "$ROOT/experiments/e7-poc/vendor/zkpdf" rev-parse HEAD)"
  echo "cargo_prove=$(cargo prove --version 2>&1 || true)"
  echo "rustc_host=$(rustc -vV | head -1)"
  echo "rustc_guest=$(rustc +succinct -vV | head -1 2>&1 || true)"
  echo "sp1_prover=${SP1_PROVER}"
} > "$R/env.txt"
python3 - "$CASES" <<'PY' > "$R/cases.tsv"
import csv,sys
for r in csv.DictReader(open(sys.argv[1], encoding='utf-8')):
    print('\t'.join(r[k] for k in ('item_id','variant','pdf','page','page_index','substring','offset','native_accept')))
PY
while IFS=$'\t' read -r item variant pdf page page_index substring offset native; do
  set +e
  "$BIN" --execute --pdf-path "$pdf" --page "$page_index" --substring "$substring" --offset "$offset" \
    > "$R/$item.stdout.txt" 2> "$R/$item.stderr.txt"
  code=$?
  set -e
  echo "$code" > "$R/$item.exit"
  echo "== $item exit=$code"
  grep -aE "Substring matches|Number of cycles" "$R/$item.stdout.txt" || true
done < "$R/cases.tsv"
python3 "$HERE/summarize_sp1_cases.py"
