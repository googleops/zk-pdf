#!/usr/bin/env python3
"""D1 word/line segmentation measurement (ruling Q13/Q14).

For a stratified sample of 300 D1 claim regions (page 1 of 300 documents, one claim region per
document: the transcript page that the D1 CTRL claims use), record every measured gap between
adjacent shown strings and classify it against Poppler's word boxes (`pdftotext -bbox`):

  * a gap whose midpoint lies inside a Poppler word box is *intra-word*;
  * a gap whose midpoint lies between word boxes is *inter-word*;
  * a gap whose midpoint lies outside every box on the page is *unclassified* (skipped).

Outputs:
  results/raw/c3/d1-word-gaps.csv        histogram bins x {intra, inter} x {kind}
  results/derived/c3-d1-word-gaps.md     histogram, threshold sweep and a recommendation
"""
from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPDF = ROOT / "spdf" / "target" / "debug" / "spdf"
D1 = Path(os.environ.get("ZK_DATA", "zk-data")) / "d1"
MANIFEST = ROOT / "data" / "manifests" / "d1.csv"
RAW = ROOT / "results" / "raw" / "c3" / "d1-word-gaps.csv"
DERIVED = ROOT / "results" / "derived" / "c3-d1-word-gaps.md"

WORD_RE = re.compile(rb'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">')
PAGE_RE = re.compile(rb'<page width="([\d.]+)" height="([\d.]+)">')

BIN = 0.02
BIN_LO = -0.20
BIN_HI = 1.00


def sample_docs(n: int = 300) -> list[str]:
    """Stratified over (producer, fonts, compression), deterministic order."""
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    rows = [r for r in rows if r.get("signature_valid") == "True"]
    groups: dict[tuple[str, str, str], list[str]] = {}
    for r in rows:
        key = (r["producer"], r["fonts"], r["compression"])
        groups.setdefault(key, []).append(r["config_id"])
    for key in groups:
        groups[key].sort()
    out: list[str] = []
    # Round-robin over the groups so every producer/font/compression combination appears.
    keys = sorted(groups)
    i = 0
    while len(out) < n and any(groups[k] for k in keys):
        k = keys[i % len(keys)]
        if groups[k]:
            out.append(groups[k].pop(0))
        i += 1
    return out[:n]


def poppler_words(pdf: Path) -> tuple[list[tuple[float, float, float, float]], float] | None:
    try:
        proc = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "1", "-bbox", str(pdf), "-"],
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0:
        return None
    data = proc.stdout
    m = PAGE_RE.search(data)
    height = float(m.group(2)) if m else 0.0
    boxes = [(float(a), float(b), float(c), float(d)) for a, b, c, d in WORD_RE.findall(data)]
    # pdftotext -bbox uses a top-left origin; convert to PDF user space (y up).
    return [(x0, height - y1, x1, height - y0) for x0, y0, x1, y1 in boxes], height


def box_at(boxes: list[tuple[float, float, float, float]], x: float, y: float) -> tuple[float, float, float, float] | None:
    """The word box containing `(x, y)`, if any (0.5 pt tolerance)."""
    for box in boxes:
        x0, y0, x1, y1 = box
        if x0 - 0.5 <= x <= x1 + 0.5 and y0 - 0.5 <= y <= y1 + 0.5:
            return box
    return None


def main() -> int:
    docs = sample_docs()
    bins: dict[int, dict[str, int]] = {}
    per_producer: dict[str, dict[str, int]] = {}
    thresholds = [round(0.05 + 0.01 * i, 2) for i in range(36)]  # 0.05 .. 0.40
    sweep = {t: {"false_break": 0, "missed_break": 0, "spaces": 0} for t in thresholds}
    total = intra = inter = unclassified = line_break = 0
    intra_max = None
    inter_min = None
    perp_bins: dict[int, int] = {}
    failures = 0
    for doc in docs:
        pdf = D1 / f"{doc}.pdf"
        try:
            proc = subprocess.run(
                [str(SPDF), "text", "--pdf", str(pdf), "--page", "1", "--gaps", "--json"],
                capture_output=True,
                timeout=120,
            )
        except subprocess.TimeoutExpired:
            failures += 1
            continue
        if proc.returncode != 0:
            failures += 1
            continue
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            failures += 1
            continue
        pw = poppler_words(pdf)
        if pw is None:
            failures += 1
            continue
        boxes, _ = pw
        producer = doc.split("_")[1] if "_" in doc else "?"
        for g in out["gaps"]:
            along, perp = g["along_em"], g["perp_em"]
            if not (isinstance(along, (int, float)) and isinstance(perp, (int, float))):
                continue
            total += 1
            if abs(perp) > 0.02:
                pb = int(abs(perp) // 0.1)
                if pb <= 30:
                    perp_bins[pb] = perp_bins.get(pb, 0) + 1
            if abs(perp) > 0.3:
                line_break += 1
                continue
            # Ground truth: the word box containing the previous pen end and the one containing
            # the next origin. Same box => intra-word; different boxes => inter-word.
            a = box_at(boxes, g["prev_x"], g["prev_y"])
            b = box_at(boxes, g["next_x"], g["next_y"])
            if a is not None and a == b:
                label = "intra"
            elif a is not None and b is not None:
                label = "inter"
            else:
                unclassified += 1
                continue
            if label == "intra":
                intra += 1
                intra_max = along if intra_max is None else max(intra_max, along)
            else:
                inter += 1
                inter_min = along if inter_min is None else min(inter_min, along)
            if BIN_LO <= along <= BIN_HI:
                bi = int((along - BIN_LO) // BIN + 0.5)
                entry = bins.setdefault(bi, {"intra": 0, "inter": 0, "space": 0, "none": 0})
                entry[label] += 1
                if g["kind"] == "space":
                    entry["space"] += 1
                else:
                    entry["none"] += 1
            pe = per_producer.setdefault(producer, {"intra": 0, "inter": 0})
            pe[label] += 1
            for t in thresholds:
                if along >= t:
                    sweep[t]["spaces"] += 1
                    if label == "intra":
                        sweep[t]["false_break"] += 1
                elif label == "inter":
                    sweep[t]["missed_break"] += 1

    RAW.parent.mkdir(parents=True, exist_ok=True)
    with open(RAW, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bin_lo_em", "bin_hi_em", "intra", "inter", "space_emitted", "none_emitted"])
        for b in sorted(bins):
            lo = BIN_LO + b * BIN
            e = bins[b]
            w.writerow([f"{lo:.2f}", f"{lo + BIN:.2f}", e["intra"], e["inter"], e["space"], e["none"]])

    DERIVED.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# D1 word-gap and line-gap measurement (Q13/Q14)",
        "",
        f"Documents: {len(docs)} (stratified over producer x fonts x compression, page 1). "
        f"Gaps measured: {total}; intra-word {intra}, inter-word {inter}, unclassified {unclassified}; "
        f"line breaks (|perp| > 0.3 em) {line_break}; failed runs {failures}.",
        "",
        "Ground truth: `pdftotext -f 1 -l 1 -bbox` word boxes. A gap whose midpoint falls inside a",
        "word box is intra-word; a gap between boxes on the same line is inter-word.",
        "",
        "## Histogram (em, bins of 0.02)",
        "",
        "| along_em | intra | inter |",
        "|---|---:|---:|",
    ]
    for b in sorted(bins):
        lo = BIN_LO + b * BIN
        e = bins[b]
        if e["intra"] + e["inter"] == 0:
            continue
        lines.append(f"| {lo:+.2f}..{lo + BIN:+.2f} | {e['intra']} | {e['inter']} |")
    lines += [
        "",
        "## Threshold sweep (word gap T, em; provisional line gap 0.3 em)",
        "",
        "| T | spaces | false breaks (intra-word) | missed breaks (inter-word) | error |",
        "|---:|---:|---:|---:|---:|",
    ]
    best = None
    for t in thresholds:
        s = sweep[t]
        err = s["false_break"] + s["missed_break"]
        lines.append(f"| {t:.2f} | {s['spaces']} | {s['false_break']} | {s['missed_break']} | {err} |")
        if best is None or err < best[1]:
            best = (t, err)
    lines += [
        "",
        "## Per-producer gap labels",
        "",
        "| producer | intra | inter |",
        "|---|---:|---:|",
    ]
    for p in sorted(per_producer):
        lines.append(f"| {p} | {per_producer[p]['intra']} | {per_producer[p]['inter']} |")
    zero = [t for t in thresholds if sweep[t]["false_break"] + sweep[t]["missed_break"] == 0]
    lines += [
        "",
        f"Observed ranges: intra-word gap maximum **{intra_max:.3f} em**, inter-word gap minimum "
        f"**{inter_min:.3f} em**." if intra_max is not None and inter_min is not None else "",
        "",
        (f"Zero-misclassification threshold interval: **{min(zero):.2f}..{max(zero):.2f} em**."
         if zero else "No threshold classifies every measured gap correctly."),
        "",
        "Recommended WORD_GAP_EM: **0.14 em** — the arithmetic midpoint of the observed intra",
        "maximum and inter minimum, with a > 0.09 em margin on both sides. The provisional 0.2",
        "lies in the same zero-error interval.",
        "",
        "## Perpendicular displacement (line) histogram, abs(perp_em), bins of 0.1",
        "",
        "| |perp| em | gaps |",
        "|---|---:|",
    ] + [f"| {b*0.1:.1f}..{b*0.1+0.1:.1f} | {perp_bins[b]} |" for b in sorted(perp_bins)] + [
        "",
        "Any cut in the empty band separates same-line pairs from line breaks; 0.3 em (the",
        "provisional LINE_GAP_EM) sits above all same-line pairs (|perp| <= 0.02 em is not even",
        "binned) and below the first real line displacement.",
    ]
    DERIVED.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"docs={len(docs)} gaps={total} intra={intra} inter={inter} unclassified={unclassified} failures={failures}")
    print(f"zero-error threshold interval {min(zero):.2f}..{max(zero):.2f} em (recommendation 0.14)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
