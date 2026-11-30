"""Pick 2 native-accepted items per variant for SP1 execute-only confirmation."""
from __future__ import annotations
import argparse
import csv
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results/raw/e7a/zkpdf-native.csv"
D3_ITEMS = Path(os.environ.get("ZK_DATA", "zk-data")) / "d3/items"
OUT = ROOT / "results/raw/e7a/sp1-cases.csv"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(RAW))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--items-root", default=str(D3_ITEMS))
    args = ap.parse_args()
    rows = list(csv.DictReader(open(args.csv, encoding="utf-8")))
    items_root = Path(args.items_root)
    out = Path(args.out)
    chosen = []
    for variant in sorted({r["variant"] for r in rows}):
        accepted = [r for r in rows if r["variant"] == variant and r["zkpdf_verify_text"] == "True"]
        if not accepted:
            continue
        # Prefer a one-page item and a multi-page item, otherwise the first two.
        one = next((r for r in accepted if r["pages"] == "1"), None)
        multi = next((r for r in accepted if int(r["pages"] or 0) > 1), None)
        picks = []
        for r in (one, multi):
            if r is not None and r["item_id"] not in [p["item_id"] for p in picks]:
                picks.append(r)
        for r in accepted:
            if len(picks) >= 2:
                break
            if r["item_id"] not in [p["item_id"] for p in picks]:
                picks.append(r)
        for r in picks:
            chosen.append({
                "item_id": r["item_id"], "variant": variant,
                "pdf": str(items_root / r["item_id"] / "pdf3.pdf"),
                "page": r["page"], "page_index": r["page_index"], "substring": r["T"],
                "offset": r["zkpdf_match_offset"], "native_accept": r["zkpdf_verify_text"],
            })
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(chosen[0]))
        w.writeheader(); w.writerows(chosen)
    print(f"wrote {len(chosen)} cases to {out}")

if __name__ == "__main__":
    main()
