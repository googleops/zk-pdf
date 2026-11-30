#!/usr/bin/env python3
"""Resolve the fixed H3' corpus and claims (spec §1–2).

Writes `experiments/h3/work/docs.csv` with one row per document. Aborts (exit 1) if any document
cannot be resolved with a matching sha256. Claim comes from `results/raw/c2/native-claims.jsonl`
joined on pdf sha256; `page` is converted to SPDF's 1-based page.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, sha256_file, write_csv  # noqa: E402

ZK_DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
D1_ROOTS = [ZK_DATA / "d1"]
D2_ROOT = ZK_DATA / "d2"
CLAIMS = ROOT / "results" / "raw" / "c2" / "native-claims.jsonl"


def resolve_d1() -> list[dict]:
    rows = list(csv.DictReader(open(ROOT / "data" / "manifests" / "c2-d1-sample.csv",
                                    newline="", encoding="utf-8")))
    out, missing = [], []
    for r in rows:
        want = r["file_sha256"]
        name = r["config_id"] + ".pdf"
        hit = None
        for root in D1_ROOTS:
            p = root / name
            if p.exists() and sha256_file(p) == want:
                hit = p
                break
        if hit is None:
            missing.append(r["config_id"])
            continue
        out.append({
            "corpus": "D1",
            "doc_id": r["config_id"],
            "path": str(hit),
            "sha256": want,
            "file_bytes": int(r["file_bytes"]),
            "publisher": "",
            "weight_publisher": "1",
        })
    return out, missing


def resolve_d2() -> list[dict]:
    rows = list(csv.DictReader(open(ROOT / "data" / "manifests" / "c2-d2-docs.csv",
                                    newline="", encoding="utf-8")))
    out, missing = [], []
    for r in rows:
        p = D2_ROOT / (r["doc_id"] + ".pdf")
        if not p.exists() or sha256_file(p) != r["sha256"]:
            missing.append(r["doc_id"])
            continue
        out.append({
            "corpus": "D2",
            "doc_id": r["doc_id"],
            "path": str(p),
            "sha256": r["sha256"],
            "file_bytes": int(r["bytes"]),
            "publisher": r["publisher"],
            "weight_publisher": r["d2_weight_publisher"],
        })
    return out, missing


def main() -> int:
    d1, miss1 = resolve_d1()
    d2, miss2 = resolve_d2()
    missing = [("D1", x) for x in miss1] + [("D2", x) for x in miss2]
    if missing:
        print("MISSING DOCUMENTS (sha256 mismatch or absent):", file=sys.stderr)
        for corpus, doc in missing:
            print(f"  {corpus} {doc}", file=sys.stderr)
        return 1

    claims = {}
    for line in open(CLAIMS, encoding="utf-8"):
        r = json.loads(line)
        claims[r["sha256"]] = r

    rows = []
    for d in d1 + d2:
        c = claims.get(d["sha256"])
        if c is None:
            print(f"no C2 claim row for {d['corpus']} {d['doc_id']} {d['sha256']}", file=sys.stderr)
            return 1
        supported = c.get("status") == "supported"
        rows.append({
            **d,
            "c2_status": c.get("status", ""),
            "c2_reject_class": c.get("reject_class", ""),
            "c2_reject_detail": c.get("reject_detail", ""),
            "claim_source": "c2" if supported else "none",
            "page": int(c["page"]) + 1 if supported else "",
            "substring": c.get("substring", "") if supported else "",
        })

    fields = ["corpus", "doc_id", "path", "sha256", "file_bytes", "publisher",
              "weight_publisher", "c2_status", "c2_reject_class", "c2_reject_detail",
              "claim_source", "page", "substring"]
    write_csv(WORK / "docs.csv", fields, rows)
    n_sup = sum(r["claim_source"] == "c2" for r in rows)
    print(f"resolved {len(rows)} documents ({len(d1)} D1, {len(d2)} D2); "
          f"{n_sup} with a C2 claim, {len(rows) - n_sup} no_c2_claim")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
