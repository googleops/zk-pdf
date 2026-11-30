"""E7d summary: ISA-1z (classic D1) vs ISA-1zz (xref-stream D1), all systems."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E7C = ROOT / "results/raw/e7c"
E7D = ROOT / "results/raw/e7d"
OUT_CSV = ROOT / "results/derived/e7d-isa1zz-summary.csv"
OUT_MD = ROOT / "results/derived/e7d-isa1zz-summary.md"
ISA1ZZ_MANIFEST = ROOT / "data/manifests/d3-adaptive-isa1zz.csv"

SYSTEMS = [
    ("zkpdf-upstream", "dd6f3ac"),
    ("zkpdf-initiative", "34b657e"),
    ("projectzkm-zkpdf", "f35755b"),
    ("wisk", "62f2095"),
    ("kushmanmb", "d09fe07"),
    ("ziren", "170b6b9"),
    ("ultratokenizer", "2edabdb"),
]
KEYS = ["D3-CTRL-1", "D3-SH-H1", "D3-SH-R1", "D3-SWA-2z"]


def e7c_rows(system: str) -> list[dict]:
    if system == "zkpdf-upstream":
        rows = []
        for name in ("zkpdf-native.csv", "zkpdf-native-adaptive.csv"):
            for r in csv.DictReader(open(ROOT / "results/raw/e7a" / name, encoding="utf-8")):
                rows.append({
                    "item_id": r["item_id"], "variant": r["variant"],
                    "accept": r["zkpdf_verify_text"] == "True",
                    "claimed_false": r["claimed_text_rendered"] == "False",
                })
        return rows
    return [{
        "item_id": r["item_id"], "variant": r["variant"],
        "accept": r["accept"] == "True", "claimed_false": False,
    } for r in csv.DictReader(open(E7C / f"{system}.csv", encoding="utf-8"))]


def e7d_rows(system: str) -> list[dict]:
    rows = [{
        "item_id": r["item_id"], "variant": r["variant"],
        "accept": r["accept"] == "True", "claimed_false": False,
    } for r in csv.DictReader(open(E7D / f"{system}-isa1zz.csv", encoding="utf-8"))]
    return rows


def main() -> None:
    claimed_false = {
        r["item_id"]: r["claimed_text_rendered"] == "False"
        for r in csv.DictReader(open(ISA1ZZ_MANIFEST, encoding="utf-8"))
    }
    base_claimed_false = {}
    for name in ("zkpdf-native.csv", "zkpdf-native-adaptive.csv"):
        for r in csv.DictReader(open(ROOT / "results/raw/e7a" / name, encoding="utf-8")):
            base_claimed_false[r["item_id"]] = r["claimed_text_rendered"] == "False"
    recs = []
    for system, commit in SYSTEMS:
        old = e7c_rows(system)
        new = e7d_rows(system)
        for r in old:
            r["claimed_false"] = base_claimed_false.get(r["item_id"], False)
        for r in new:
            r["claimed_false"] = claimed_false.get(r["item_id"], False)
        rec = {
            "system": system,
            "commit": commit,
            "d3_adaptive_accept": sum(r["accept"] for r in old),
            "d3_adaptive_fooled": sum(r["accept"] and r["claimed_false"] for r in old),
            "isa1z_accept": sum(r["accept"] for r in old if r["variant"] == "D3-ISA-1z"),
            "isa1zz_accept": sum(r["accept"] for r in new),
            "isa1zz_fooled": sum(r["accept"] and r["claimed_false"] for r in new),
        }
        for v in KEYS:
            rec[v] = sum(r["accept"] for r in old if r["variant"] == v)
        rec["total_1140_accept"] = rec["d3_adaptive_accept"] + rec["isa1zz_accept"]
        rec["total_1140_fooled"] = rec["d3_adaptive_fooled"] + rec["isa1zz_fooled"]
        recs.append(rec)

    fields = ["system", "commit", "d3_adaptive_accept", "d3_adaptive_fooled",
              "isa1z_accept", "isa1zz_accept", "isa1zz_fooled",
              "total_1140_accept", "total_1140_fooled"] + KEYS
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(recs)

    lines = [
        "# E7d — ISA-1z (classic D1) vs ISA-1zz (xref-stream D1)",
        "",
        "Both variants use the same manipulation: replace the existing page",
        "object with an unsigned `/Contents`, keep `/Root`, append a classic",
        "xref + trailer. The only difference is the signed base's xref encoding.",
        "Each cell is accepts / 60.",
        "",
        "| System | commit | ISA-1z (classic) | ISA-1zz (xref streams) | full 1140 accept | full fooled |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in recs:
        lines.append(
            f"| {r['system']} | `{r['commit']}` | {r['isa1z_accept']}/60 | "
            f"{r['isa1zz_accept']}/60 | {r['total_1140_accept']} | {r['total_1140_fooled']} |")
    lines += ["", "`full` = 960 D3 + 120 adaptive (ISA-1z/SWA-2z) + 60 ISA-1zz. "
              "Per-variant controls for the original 1080 are in "
              "`results/derived/e7c-binding-summary.md`."]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT_MD)


if __name__ == "__main__":
    main()
