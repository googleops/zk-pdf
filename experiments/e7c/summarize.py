"""Summarise E7c binding runs into results/derived/e7c-binding-summary.{csv,md}."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results/raw/e7c"
OUT_CSV = ROOT / "results/derived/e7c-binding-summary.csv"
OUT_MD = ROOT / "results/derived/e7c-binding-summary.md"

SYSTEMS = [
    ("zkpdf-upstream", "dd6f3ac", "baseline (E7a)"),
    ("zkpdf-initiative", "34b657e", "stale upstream snapshot"),
    ("projectzkm-zkpdf", "f35755b", "upstream snapshot"),
    ("wisk", "62f2095", "copied pdf-utils"),
    ("kushmanmb", "d09fe07", "fork, older validator"),
    ("ziren", "170b6b9", "Ziren port"),
    ("ultratokenizer", "2edabdb", "coverage validator"),
]
KEYS = ["D3-CTRL-1", "D3-ISA-1", "D3-ISA-4", "D3-SH-H1", "D3-SH-R1",
        "D3-SWA-2", "D3-ISA-1z", "D3-SWA-2z"]
CLASSES = ["accepted", "parse_failure", "signature_failure", "text_not_extracted",
           "invalid_cms", "unsigned_revision", "coverage_reject", "rejected", "other"]


def load_system(name: str, commit: str, note: str):
    if name == "zkpdf-upstream":
        rows = []
        for f in ("zkpdf-native.csv", "zkpdf-native-adaptive.csv"):
            for r in csv.DictReader(open(ROOT / "results/raw/e7a" / f, encoding="utf-8")):
                rows.append({
                    "item_id": r["item_id"], "variant": r["variant"],
                    "accept": r["zkpdf_verify_text"] == "True",
                    "reject_class": r["reject_class"],
                    "claimed_false": r["claimed_text_rendered"] == "False",
                })
    else:
        path = RAW / f"{name}.csv"
        rows = [{
            "item_id": r["item_id"], "variant": r["variant"],
            "accept": r["accept"] == "True",
            "reject_class": r["reject_class"],
            "claimed_false": False,
        } for r in csv.DictReader(open(path, encoding="utf-8"))]
        base = {}
        for f in ("zkpdf-native.csv", "zkpdf-native-adaptive.csv"):
            for r in csv.DictReader(open(ROOT / "results/raw/e7a" / f, encoding="utf-8")):
                base[r["item_id"]] = r["claimed_text_rendered"] == "False"
        for r in rows:
            r["claimed_false"] = base.get(r["item_id"], False)
    rec = {"system": name, "commit": commit, "note": note, "n": len(rows),
           "accept": sum(r["accept"] for r in rows),
           "fooled": sum(r["accept"] and r["claimed_false"] for r in rows)}
    for v in KEYS:
        rec[v] = sum(r["accept"] for r in rows if r["variant"] == v)
    for c in CLASSES:
        rec[c] = sum(r["reject_class"] == c for r in rows)
    return rec


def main():
    recs = [load_system(*s) for s in SYSTEMS]
    fields = ["system", "commit", "note", "n", "accept", "fooled"] + KEYS + CLASSES
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(recs)

    lines = [
        "# E7c binding runs (D3 + adaptive, pdf3)",
        "",
        "One row per runnable implementation. `accept` is the system's own claim verdict "
        "on pdf3; `fooled` counts accepts where the corpus says `claimed_text_rendered=false`. "
        "Timing is pilot (16 workers, host loadavg ≈ 59.6), so only counts are used.",
        "",
        "| System | Commit | n | accept | fooled | CTRL | ISA-1 | ISA-4 | H1 | R1 | SWA-2 | ISA-1z | SWA-2z |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in recs:
        lines.append(
            f"| {r['system']} | `{r['commit']}` | {r['n']} | {r['accept']} | {r['fooled']} | "
            + " | ".join(str(r[k]) for k in KEYS) + " |")
    lines += ["", "## Reject classes", "",
              "| System | " + " | ".join(CLASSES) + " |",
              "|---|" + "---:|" * len(CLASSES)]
    for r in recs:
        lines.append(f"| {r['system']} | " + " | ".join(str(r[c]) for c in CLASSES) + " |")
    lines += ["", "Source rows: `results/raw/e7c/<system>.csv`; baseline from "
              "`results/raw/e7a/zkpdf-native{,-adaptive}.csv`."]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT_MD)


if __name__ == "__main__":
    main()
