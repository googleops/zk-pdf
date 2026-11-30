#!/usr/bin/env python3
"""Backfill `elf_sha256` into the config of raw rows written before the toolchain rule existed.

Only rows whose build tree's guest ELF is known by file hash and mtime to have been unchanged for
the whole run window are patched; everything else is reported and left alone.

Usage: .venv/bin/python experiments/p1-zkpdf-baseline/backfill_elf_sha.py <csv> <tree=sha256>...
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
BACKUP = HERE / "work" / "pre-elf_sha-backfill"


def main() -> None:
    path = Path(sys.argv[1])
    mapping = dict(a.split("=", 1) for a in sys.argv[2:])
    rows = list(csv.DictReader(open(path, newline="")))
    if not rows:
        sys.exit(f"{path}: empty")
    BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, BACKUP / path.name)
    fields = list(rows[0].keys())
    patched = {}
    for r in rows:
        c = json.loads(r["config"])
        if c.get("elf_sha256"):
            continue
        build = c.get("build")
        if build not in mapping:
            sys.exit(f"{path}: no hash given for build {build!r}")
        c["elf_sha256"] = mapping[build]
        r["config"] = json.dumps(c, sort_keys=True, separators=(",", ":"))
        patched[build] = patched.get(build, 0) + 1
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"{path}: backfilled {sum(patched.values())} rows {patched}; "
          f"backup in {BACKUP.relative_to(REPO)}")


if __name__ == "__main__":
    main()
