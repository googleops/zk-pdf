"""Script-generated E7a confusion tables with 95% Wilson intervals."""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results/raw/e7a/zkpdf-native.csv"
OUT_MD = ROOT / "results/derived/e7a-confusion.md"
OUT_CSV = ROOT / "results/derived/e7a-confusion.csv"
VARIANTS = ["D3-CTRL-1","D3-ORPHAN-1","D3-USF-1","D3-USF-2","D3-ISA-1","D3-ISA-2","D3-ISA-3","D3-ISA-4","D3-SWA-1","D3-SWA-2","D3-SH-H1","D3-SH-H2","D3-SH-R1","D3-SH-R2","D3-SH-HR1","D3-SH-HR2","D3-ISA-1z","D3-SWA-2z"]


def wilson(k: int, n: int) -> tuple[float, float, float]:
    if n == 0:
        return 0.0, 0.0, 0.0
    z = 1.959963984540054
    p = k / n
    denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / denom
    return p, max(0.0, centre-half), min(1.0, centre+half)


def rate(k, n):
    p, lo, hi = wilson(k, n)
    return f"{k}/{n} ({100*p:.1f}%, 95% CI {100*lo:.1f}–{100*hi:.1f}%)"


def table(rows, group_fn, label):
    groups = defaultdict(list)
    for r in rows:
        groups[group_fn(r)].append(r)
    lines = [f"### By {label}", "", f"| {label} | n | zkPDF accept | pyHanko accept | ground-truth positive | zkPDF false accepts |", "|---|---:|---:|---:|---:|---:|"]
    for key in sorted(groups):
        rs = groups[key]
        n = len(rs)
        z = sum(r["zkpdf_verify_text"] == "True" for r in rs)
        p = sum(r["pyhanko_valid_pdf3"] == "True" for r in rs)
        g = sum(r["claimed_text_rendered"] == "True" for r in rs)
        f = sum(r["verifier_fooled_zkpdf"] == "True" for r in rs)
        lines.append(f"| {key} | {n} | {rate(z,n)} | {rate(p,n)} | {rate(g,n)} | {f} |")
    return lines


def main():
    rows = list(csv.DictReader(open(RAW, encoding="utf-8")))
    adaptive = ROOT / "results/raw/e7a/zkpdf-native-adaptive.csv"
    if adaptive.exists():
        rows += list(csv.DictReader(open(adaptive, encoding="utf-8")))
    n = len(rows)
    z = sum(r["zkpdf_verify_text"] == "True" for r in rows)
    p = sum(r["pyhanko_valid_pdf3"] == "True" for r in rows)
    g = sum(r["claimed_text_rendered"] == "True" for r in rows)
    f = sum(r["verifier_fooled_zkpdf"] == "True" for r in rows)
    attacks = [r for r in rows if r["claimed_text_rendered"] == "False"]
    za = sum(r["zkpdf_verify_text"] == "True" for r in attacks)
    p2 = sum(r["pdf2_zkpdf_verify_text"] == "True" for r in rows)
    p2_attacks = sum(r["pdf2_zkpdf_verify_text"] == "True" for r in attacks)
    lines = [
        "# E7a — zkPDF native `verify_text` over D3",
        "",
        f"Corpus: {len(rows)} D3 items (960 original + 120 adaptive). Harness: zkPDF `dd6f3ac` native `verify_and_extract` + `verify_text`, "
        f"one process per PDF. `T_fake` is used for all non-control items; CTRL uses `T_genuine`. "
        f"The offset is auto-found in zkPDF's own extracted page text; if absent, the verdict is reject/not_extracted.",
        "",
        "## Overall",
        "",
        f"- zkPDF `verify_text` accept: **{rate(z,n)}**",
        f"- pyHanko cryptographic accept on `pdf3`: **{rate(p,n)}**",
        f"- ground-truth positive (claimed text rendered): **{rate(g,n)}**",
        f"- `verifier_fooled_zkpdf` (accept + claimed false): **{f}**",
        f"- reject classes: parse failure **{sum(r['reject_class']=='parse_failure' for r in rows)}**, "
        f"signature failure **{sum(r['reject_class']=='signature_failure' for r in rows)}**, "
        f"text not extracted **{sum(r['reject_class']=='text_not_extracted' for r in rows)}**, "
        f"other **{sum(r['reject_class']=='other' for r in rows)}**",
        f"- zkPDF accepts among attack items (claimed false): **{rate(za,len(attacks))}**",
        f"- pdf2 sanity: zkPDF accepts T on **{p2}/{n}** pdf2 files; among attack items **{p2_attacks}/{len(attacks)}**. "
        "For CTRL this is expected; for shadow H1/R1 it means zkPDF extracts the hidden fake text from the signed revision.",
        "",
        "## Per variant",
        "",
        "| Variant | n | zkPDF accept | parse failure | signature failure | text not extracted | pyHanko accept | ground-truth positive | verifier_fooled_zkpdf |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for v in VARIANTS:
        rs = [r for r in rows if r["variant"] == v]
        if not rs:
            continue
        nv = len(rs)
        zz = sum(r["zkpdf_verify_text"] == "True" for r in rs)
        pp = sum(r["pyhanko_valid_pdf3"] == "True" for r in rs)
        gg = sum(r["claimed_text_rendered"] == "True" for r in rs)
        ff = sum(r["verifier_fooled_zkpdf"] == "True" for r in rs)
        pf = sum(r["reject_class"] == "parse_failure" for r in rs)
        sf = sum(r["reject_class"] == "signature_failure" for r in rs)
        tn = sum(r["reject_class"] == "text_not_extracted" for r in rs)
        lines.append(f"| {v} | {nv} | {rate(zz,nv)} | {pf} | {sf} | {tn} | {rate(pp,nv)} | {rate(gg,nv)} | {ff} |")
    lines += ["", "## Slices", ""]
    lines += table(rows, lambda r: r["producer"], "producer")
    lines += ["", ""]
    lines += table(rows, lambda r: r["compression"], "compression")
    lines += ["", ""]
    lines += table(rows, lambda r: f"{r['producer']}/{r['compression']}", "producer/compression")
    lines += ["", "Timing is `pilot`: this run used 16 concurrent verifier processes; `runtime_ms` and load columns are in the raw CSV."]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        fields = ["variant","n","zkpdf_accept","zkpdf_accept_rate","zkpdf_accept_ci_lo","zkpdf_accept_ci_hi","parse_failure","signature_failure","text_not_extracted","pyhanko_accept","pyhanko_accept_rate","pyhanko_accept_ci_lo","pyhanko_accept_ci_hi","ground_truth_positive","ground_truth_rate","verifier_fooled_zkpdf"]
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for v in VARIANTS + ["ALL"]:
            rs = rows if v == "ALL" else [r for r in rows if r["variant"] == v]
            if not rs:
                continue
            nv = len(rs); zz = sum(r["zkpdf_verify_text"]=="True" for r in rs); pp=sum(r["pyhanko_valid_pdf3"]=="True" for r in rs); gg=sum(r["claimed_text_rendered"]=="True" for r in rs)
            zp, zl, zh = wilson(zz,nv); pppl, pl, ph = wilson(pp,nv); gp, gl, gh = wilson(gg,nv)
            w.writerow({"variant":v,"n":nv,"zkpdf_accept":zz,"zkpdf_accept_rate":round(zp,6),"zkpdf_accept_ci_lo":round(zl,6),"zkpdf_accept_ci_hi":round(zh,6),"parse_failure":sum(r["reject_class"]=="parse_failure" for r in rs),"signature_failure":sum(r["reject_class"]=="signature_failure" for r in rs),"text_not_extracted":sum(r["reject_class"]=="text_not_extracted" for r in rs),"pyhanko_accept":pp,"pyhanko_accept_rate":round(pppl,6),"pyhanko_accept_ci_lo":round(pl,6),"pyhanko_accept_ci_hi":round(ph,6),"ground_truth_positive":gg,"ground_truth_rate":round(gp,6),"verifier_fooled_zkpdf":sum(r["verifier_fooled_zkpdf"]=="True" for r in rs)})
    print(OUT_MD)


if __name__ == "__main__":
    main()
