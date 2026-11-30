#!/usr/bin/env python3
"""Compress the C2 raw evidence for a small commit (the uncompressed copies stay in the worktree).

Writes results/raw/c2/c2-runs.csv.gz, results/raw/c2/logs.tar.gz and
results/raw/c2/README.md (sha256 + row/run counts). Run after the measurement queue finishes.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parent.parent / "results" / "raw" / "c2"
CSV = RAW / "c2-runs.csv"
LOGS = RAW / "logs"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    for name in ("c2-runs.csv", "c2-determinism-runs.csv"):
        src_path = RAW / name
        if not src_path.exists():
            continue
        with open(src_path, "rb") as src, gzip.open(RAW / f"{name}.gz", "wb", compresslevel=9) as dst:
            for chunk in iter(lambda: src.read(1 << 20), b""):
                dst.write(chunk)
    with tarfile.open(RAW / "logs.tar.gz", "w:gz") as tar:
        for p in sorted(LOGS.iterdir()):
            tar.add(p, arcname=f"logs/{p.name}")
    rows = list(csv.DictReader(open(CSV, newline="")))
    runs = sum(1 for r in rows if r["metric"] == "exit_code")
    valid = sum(1 for r in rows if r["metric"] == "exit_code" and r["valid_claim"] == "1")
    docs = {json.loads(r["config"])["doc_id"] for r in rows if r["metric"] == "exit_code"}
    text = f"""# C2 raw evidence

The uncompressed files in this directory are git-ignored (the CSV repeats full metadata on every
row: {CSV.stat().st_size/1e6:.0f} MB; the logs are {sum(p.stat().st_size for p in LOGS.iterdir())/1e6:.0f} MB). Committed archives:

| file | bytes | sha256 | contents |
|---|---:|---|---|
| `c2-runs.csv.gz` | {Path(RAW / 'c2-runs.csv.gz').stat().st_size} | `{sha256(RAW / 'c2-runs.csv.gz')}` | gzip of `c2-runs.csv` (sha256 `{sha256(CSV)}`) |
| `c2-determinism-runs.csv.gz` | {Path(RAW / 'c2-determinism-runs.csv.gz').stat().st_size} | `{sha256(RAW / 'c2-determinism-runs.csv.gz')}` | gzip of the 2-rep determinism runs |
| `logs.tar.gz` | {Path(RAW / 'logs.tar.gz').stat().st_size} | `{sha256(RAW / 'logs.tar.gz')}` | per-run stdout/stderr/GNU-time/load snapshots |
| `native-claims.jsonl` | {Path(RAW / 'native-claims.jsonl').stat().st_size} | `{sha256(RAW / 'native-claims.jsonl')}` | native claim/reject records |

`c2-runs.csv`: {len(rows)} metric rows = {runs} runs over {len(docs)} documents; {valid} runs
have `valid_claim=1`. Long schema (AGENTS rule 2) plus `phase` and `concurrent_load` (rule 5).

Regenerate the archives with `python experiments/c2/archive_raw.py`; the derived tables in
`results/derived/c2-*` are produced by `experiments/c2/c2_analyze.py` from the uncompressed CSV.
"""
    (RAW / "README.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
