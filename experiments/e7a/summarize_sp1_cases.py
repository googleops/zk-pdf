"""Summarise execute-only SP1 cases and compare to native verify_text."""
from __future__ import annotations
import csv, os, re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
R = Path(os.environ.get("E7_SP1_R", ROOT / "results/raw/e7a/sp1-execute"))
CASES = Path(os.environ.get("E7_SP1_CASES", ROOT / "results/raw/e7a/sp1-cases.csv"))
OUT = Path(os.environ.get("E7_SP1_OUT", ROOT / "results/raw/e7a/sp1-execute.csv"))
cases = list(csv.DictReader(open(CASES, encoding="utf-8")))
rows = []
for c in cases:
    item = c["item_id"]
    stdout = (R / f"{item}.stdout.txt").read_text(errors="replace")
    m = re.search(r"Substring matches: (true|false)", stdout)
    cyc = re.search(r"Number of cycles: (\d+)", stdout)
    exit_code = int((R / f"{item}.exit").read_text().strip()) if (R / f"{item}.exit").exists() else None
    guest = m.group(1) == "true" if m else None
    native = c["native_accept"] == "True"
    rows.append({"item_id": item, "variant": c["variant"], "exit_code": exit_code,
                 "guest_substring_matches": guest, "native_verify_text": native,
                 "mismatch": (guest != native), "cycles": int(cyc.group(1)) if cyc else "",
                 "pdf": c["pdf"], "page": c["page"], "substring": c["substring"], "offset": c["offset"]})
with open(OUT, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)
print(f"wrote {len(rows)} rows; mismatches={sum(r['mismatch'] for r in rows)}")
for r in rows:
    print(r["item_id"], "exit", r["exit_code"], "guest", r["guest_substring_matches"], "native", r["native_verify_text"], "cycles", r["cycles"])
