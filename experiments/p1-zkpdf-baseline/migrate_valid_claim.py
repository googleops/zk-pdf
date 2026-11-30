#!/usr/bin/env python3
"""Add the `valid_claim` column to raw CSVs written before the valid-claim fix (AGENTS.md rule 3:
derived/rewritten tables come from a script; this one is a one-off migration requested by the
orchestrator - rows are kept, none are deleted).

`valid_claim` is derived from each run's own metrics: 1 only if exit_code == 0 and
substring_matches == 1 and guest_ok == 1. Prove-mode rows (core/groth16) do not print the guest
output, so they are 0 unless those metrics were recorded.

Usage: .venv/bin/python experiments/p1-zkpdf-baseline/migrate_valid_claim.py <csv> [<csv> ...]
"""
from __future__ import annotations

import csv
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
BACKUP = HERE / "work" / "pre-valid_claim-migration"


def migrate(path: Path) -> None:
    rows = list(csv.DictReader(open(path, newline="")))
    if not rows:
        print(f"{path}: empty")
        return
    if "valid_claim" in rows[0]:
        print(f"{path}: already migrated")
        return
    BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, BACKUP / path.name)

    # run key -> {"exit_code":..., "substring_matches":..., "guest_ok":...}
    per_run: dict[tuple, dict] = {}
    for r in rows:
        key = (r["config"], r["repetition"])
        per_run.setdefault(key, {})[r["metric"]] = r["value"]
    valid = {}
    for key, m in per_run.items():
        valid[key] = int(m.get("exit_code") == "0" and m.get("substring_matches") == "1"
                         and m.get("guest_ok") == "1")

    fields = list(rows[0].keys()) + ["valid_claim"]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            r["valid_claim"] = valid[(r["config"], r["repetition"])]
            w.writerow(r)
    n_valid = sum(1 for r in rows if valid[(r["config"], r["repetition"])] == 1)
    runs = len(per_run)
    print(f"{path}: {len(rows)} rows / {runs} runs migrated, "
          f"{sum(1 for k in per_run if valid[k] == 1)} runs valid_claim=1 "
          f"({n_valid} rows), backup in {BACKUP.relative_to(REPO)}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        migrate(Path(arg))
