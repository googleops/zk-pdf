#!/usr/bin/env python3
"""H4 (prove-quiet): fixed document selection for Phase Q.

Rule (tasks/prove-quiet.md, "Documents"), implemented exactly:
  - read results/derived/h3-efficiency.csv (Phase-2 rows);
  - eligible = rows with numeric `spdf_strict` and `zkpdf_opt` cycles;
  - for each (corpus, size_bin3) cell with >= 3 eligible documents, choose the document whose
    `spdf_strict` is closest to the cell's median (ties: smallest sha256);
  - add, for SPDF only, the D2 document with the largest `spdf_strict`, role `stress`.

Output selection CSV: system,role,corpus,doc_id,sha256,bytes,size_bin3
  - cell documents: one row for `spdf` and one for `zkpdf_opt`;
  - stress document: one `spdf` row only.

Usage: python3 experiments/prove/select.py [--h3 results/derived/h3-efficiency.csv] \
           [--out results/raw/prove/selection.csv]
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CLAIMS = REPO / "results" / "raw" / "c2" / "native-claims.jsonl"


def num(v) -> float | None:
    try:
        s = str(v).strip()
        return float(s) if s else None
    except ValueError:
        return None


def load_claims() -> dict[str, dict]:
    out = {}
    for line in CLAIMS.read_text().splitlines():
        if line.strip():
            j = json.loads(line)
            out[j["doc_id"]] = j
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--h3", default=str(REPO / "results" / "derived" / "h3-efficiency.csv"))
    ap.add_argument("--out", default=str(REPO / "results" / "raw" / "prove" / "selection.csv"))
    args = ap.parse_args()
    h3 = Path(args.h3)
    if not h3.exists():
        raise SystemExit(f"missing {h3}")
    claims = load_claims()

    eligible = []
    for r in csv.DictReader(open(h3, newline="")):
        s, z = num(r.get("spdf_strict")), num(r.get("zkpdf_opt"))
        if s is None or z is None or not str(r.get("size_bin3", "")).strip():
            continue
        doc = r["doc_id"]
        if doc not in claims:
            raise SystemExit(f"{doc}: no native claim row, cannot resolve sha256")
        eligible.append({"corpus": r["corpus"], "doc_id": doc, "size_bin3": r["size_bin3"],
                         "spdf_strict": s, "zkpdf_opt": z, "sha256": claims[doc]["sha256"],
                         "bytes": claims[doc]["bytes"]})

    cells: dict[tuple, list[dict]] = {}
    for r in eligible:
        cells.setdefault((r["corpus"], r["size_bin3"]), []).append(r)

    selected = []
    for (corpus, bin3), rows in sorted(cells.items()):
        if len(rows) < 3:
            continue
        med = statistics.median(r["spdf_strict"] for r in rows)
        best = min(rows, key=lambda r: (abs(r["spdf_strict"] - med), r["sha256"]))
        selected.append(best)

    d2 = [r for r in eligible if r["corpus"] == "D2"]
    stress = min(d2, key=lambda r: (-r["spdf_strict"], r["sha256"])) if d2 else None

    out_rows = []
    for r in selected:
        role = "cell+stress" if stress is not None and r["doc_id"] == stress["doc_id"] else "cell"
        for system in ("spdf", "zkpdf_opt"):
            out_rows.append({"system": system, "role": role, "corpus": r["corpus"],
                             "doc_id": r["doc_id"], "sha256": r["sha256"],
                             "bytes": r["bytes"], "size_bin3": r["size_bin3"]})
    if stress is not None and stress["doc_id"] not in {r["doc_id"] for r in selected}:
        out_rows.append({"system": "spdf", "role": "stress", "corpus": stress["corpus"],
                         "doc_id": stress["doc_id"], "sha256": stress["sha256"],
                         "bytes": stress["bytes"], "size_bin3": stress["size_bin3"]})

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = ["system", "role", "corpus", "doc_id", "sha256", "bytes", "size_bin3"]
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)
    print(f"wrote {out}: {len(out_rows)} rows "
          f"({len(selected)} cell documents, {1 if stress else 0} stress)")


if __name__ == "__main__":
    main()
