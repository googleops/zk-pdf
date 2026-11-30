#!/usr/bin/env python3
"""Consolidate the D2 public corpus into the canonical data store (ruling Q0).

Copies every unique document of `data/manifests/d2.csv` from the collection worktree into
`$ZK_DATA/d2/`, verifying each file's SHA-256 against the manifest. A mismatch is
logged and the file is NOT kept. Read-only on the source; no network.

Outputs:
  results/raw/c3/d2-copy.csv   one row per manifest row (doc_id, expected, actual, bytes, status)
  $ZK_DATA/d2/     verified PDFs
"""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "manifests" / "d2.csv"
ZK_DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
SRC = Path(os.environ.get("D2_ROOT", "zk-data/d2-public")) / "data/d2-public/files"
DST = ZK_DATA / "d2"
OUT = ROOT / "results" / "raw" / "c3" / "d2-copy.csv"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    DST.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out = []
    seen: dict[str, str] = {}
    ok = missing = mismatch = 0
    for row in rows:
        doc_id = row["doc_id"]
        expected = row["sha256"]
        src = SRC / f"{doc_id}.pdf"
        rec = {
            "doc_id": doc_id,
            "expected_sha256": expected,
            "actual_sha256": "",
            "bytes": "",
            "status": "",
            "source": str(src),
        }
        if not src.exists():
            rec["status"] = "missing"
            missing += 1
            out.append(rec)
            continue
        actual = sha256(src)
        rec["actual_sha256"] = actual
        rec["bytes"] = src.stat().st_size
        if actual != expected:
            rec["status"] = "sha256_mismatch"
            mismatch += 1
            out.append(rec)
            continue
        dst = DST / f"{doc_id}.pdf"
        if not dst.exists() or sha256(dst) != expected:
            tmp = dst.with_suffix(".pdf.part")
            shutil.copyfile(src, tmp)
            if sha256(tmp) != expected:
                tmp.unlink()
                rec["status"] = "copy_corrupt"
                mismatch += 1
                out.append(rec)
                continue
            tmp.replace(dst)
        rec["status"] = "ok" if doc_id not in seen else "ok_duplicate"
        seen[doc_id] = actual
        ok += 1
        out.append(rec)
    fields = list(out[0])
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(out)
    print(f"rows={len(rows)} unique={len(seen)} ok={ok} missing={missing} mismatch={mismatch}")
    print(f"canonical store: {DST} ({len(seen)} files)")
    return 0 if missing == 0 and mismatch == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
