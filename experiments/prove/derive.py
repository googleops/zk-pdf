#!/usr/bin/env python3
"""H4 (prove-quiet): derive per-(document, system) proof summaries from raw runs.

Input:  results/raw/prove/runs.csv (status=ok rows only, for the metrics)
        results/raw/prove/selection.csv (to list a skipped `stress` row)
Output: results/derived/prove-summary.csv and results/derived/prove-summary.md
        per (document, system): n, median/min/max prove_s, verify_s, peak RSS (KiB),
        proof_bytes, cycles, and the ratio of zkPDF-opt to SPDF median prove_s.
        A selected `stress` row with no run row is listed with
        status=skipped_by_orchestrator (orchestrator ruling, 2026-11-29).

Usage: python3 experiments/prove/derive.py
"""
from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RUNS = REPO / "results" / "raw" / "prove" / "runs.csv"
SELECTION = REPO / "results" / "raw" / "prove" / "selection.csv"
OUT = REPO / "results" / "derived"

FIELDS = [
    "corpus", "role", "doc_id", "system", "n", "status", "timing_classes",
    "prove_s_median", "prove_s_min", "prove_s_max",
    "verify_s_median", "verify_s_min", "verify_s_max",
    "peak_rss_kb_median", "peak_rss_kb_min", "peak_rss_kb_max",
    "proof_bytes", "cycles", "elf_sha256", "claim", "ratio_zkpdf_opt_over_spdf",
]


def num(v) -> float | None:
    try:
        s = str(v).strip()
        return float(s) if s else None
    except ValueError:
        return None


def main() -> None:
    if not RUNS.exists():
        raise SystemExit(f"missing {RUNS}")
    all_rows = list(csv.DictReader(open(RUNS, newline="")))
    rows = [r for r in all_rows if r["status"] == "ok" and r["timing_class"] != "smoke"]
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["doc_id"], r["system"]), []).append(r)

    summary = []
    for (doc, system), all_g in sorted(groups.items()):
        # Paper-grade rows are the result; fall back to pilot rows only when no paper row exists.
        g = [r for r in all_g if r["timing_class"] == "paper"] or all_g
        prove = [num(r["prove_s"]) for r in g]
        verify = [num(r["verify_s"]) for r in g]
        rss = [num(r["peak_rss_kb"]) for r in g]
        prove = [x for x in prove if x is not None]
        verify = [x for x in verify if x is not None]
        rss = [x for x in rss if x is not None]
        cfg = json.loads(g[0]["config"])
        pb = next((r["proof_bytes"] for r in g if str(r["proof_bytes"]).strip()), "")
        cyc = next((r["cycles"] for r in g if str(r["cycles"]).strip()), "")
        summary.append({
            "corpus": g[0]["corpus"],
            "role": g[0]["role"],
            "doc_id": doc,
            "system": system,
            "n": len(g),
            "status": "ok",
            "timing_classes": ";".join(sorted({r["timing_class"] for r in g})),
            "prove_s_median": round(statistics.median(prove), 3) if prove else "",
            "prove_s_min": round(min(prove), 3) if prove else "",
            "prove_s_max": round(max(prove), 3) if prove else "",
            "verify_s_median": round(statistics.median(verify), 6) if verify else "",
            "verify_s_min": round(min(verify), 6) if verify else "",
            "verify_s_max": round(max(verify), 6) if verify else "",
            "peak_rss_kb_median": round(statistics.median(rss)) if rss else "",
            "peak_rss_kb_min": round(min(rss)) if rss else "",
            "peak_rss_kb_max": round(max(rss)) if rss else "",
            "proof_bytes": pb,
            "cycles": cyc,
            "elf_sha256": g[0]["elf_sha256"],
            "claim": json.dumps(cfg.get("claim", {}), sort_keys=True),
            "ratio_zkpdf_opt_over_spdf": "",
        })

    spdf = {r["doc_id"]: num(r["prove_s_median"]) for r in summary if r["system"] == "spdf"}
    for r in summary:
        if r["system"] in ("zkpdf_opt", "zkpdf-opt"):
            s = spdf.get(r["doc_id"])
            z = num(r["prove_s_median"])
            if s and z:
                r["ratio_zkpdf_opt_over_spdf"] = round(z / s, 3)

    skipped = []
    if SELECTION.exists():
        measured = {(r["doc_id"], r["system"]) for r in summary}
        for row in csv.DictReader(open(SELECTION, newline="")):
            if "stress" not in str(row.get("role", "")).split("+"):
                continue
            key = (row["doc_id"], row["system"])
            if key in measured:
                continue
            skipped.append({
                "corpus": row["corpus"], "role": row["role"], "doc_id": row["doc_id"],
                "system": row["system"], "n": 0, "status": "skipped_by_orchestrator",
                "timing_classes": "", "prove_s_median": "", "prove_s_min": "",
                "prove_s_max": "", "verify_s_median": "", "verify_s_min": "",
                "verify_s_max": "", "peak_rss_kb_median": "", "peak_rss_kb_min": "",
                "peak_rss_kb_max": "", "proof_bytes": "", "cycles": "",
                "elf_sha256": "", "claim": "", "ratio_zkpdf_opt_over_spdf": "",
            })
    summary.extend(skipped)

    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "prove-summary.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(summary)

    md = [
        "# Prove summary (H4)",
        "",
        f"Input: `results/raw/prove/runs.csv` ({len(all_rows)} rows, {len(rows)} status=ok, "
        f"timing_class!=smoke). "
        f"Generated by `experiments/prove/derive.py`.",
        "",
        "| corpus | role | document | system | n | status | prove_s median [min, max] | "
        "verify_s median [min, max] | peak RSS KiB median | proof_bytes | cycles | "
        "zkpdf_opt/spdf prove_s |",
        "|---|---|---|---|---:|---|---|---|---:|---:|---:|---:|",
    ]
    for r in summary:
        md.append(
            f"| {r['corpus']} | {r['role']} | {r['doc_id']} | {r['system']} | {r['n']} | "
            f"{r['status']} | "
            f"{r['prove_s_median']} [{r['prove_s_min']}, {r['prove_s_max']}] | "
            f"{r['verify_s_median']} [{r['verify_s_min']}, {r['verify_s_max']}] | "
            f"{r['peak_rss_kb_median']} | {r['proof_bytes']} | {r['cycles']} | "
            f"{r['ratio_zkpdf_opt_over_spdf']} |")
    excluded = [r for r in all_rows if r["status"] != "ok"]
    md += ["", f"Excluded rows (status != ok): {len(excluded) + len(skipped)}"]
    for r in excluded:
        md.append(f"- {r['system']} {r['doc_id']} rep{r['repetition']}: {r['status']} "
                  f"(wall_s={r['wall_s']}, timing_class={r['timing_class']})")
    for r in skipped:
        md.append(f"- {r['system']} {r['doc_id']} role={r['role']}: {r['status']}")
    (OUT / "prove-summary.md").write_text("\n".join(md) + "\n")
    print(f"wrote {csv_path} ({len(summary)} rows) and {OUT / 'prove-summary.md'}")


if __name__ == "__main__":
    main()
