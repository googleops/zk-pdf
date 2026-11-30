#!/usr/bin/env python3
"""Derive the H3' tables (spec §6). No prose, no verdicts.

Inputs
  experiments/h3/work/docs.csv                  resolved corpus + C2 claims
  results/raw/h3/native.csv                     R-native
  results/raw/h3/native-diag.csv                R-native-diag
  results/raw/h3/exec-off.csv                   R-exec-off
  results/raw/h3/exec-strict.csv                R-exec-strict
  results/raw/h3/exec-prof.csv                  R-exec-prof
  results/derived/c2-breakdown.csv              zkPDF stock/opt cycles (reused)
  results/raw/c2/c2-runs.csv.gz                 zkPDF ELF sha256 per build

Outputs
  results/derived/h3-efficiency.csv
  results/derived/h3-summary.csv
  results/derived/h3-summary.md
  results/derived/h3-usability.csv
  results/derived/h3-usability.md
  results/derived/h3-regions.csv
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (BIN3, BIN5, DER, ELF, ELF_PROF, RAW, ROOT, SPDF, WORK, bin3, bin5,  # noqa: E402
                    read_csv, sha256_file, write_csv)

REGIONS = ["sig_derive", "xref_build", "reach", "cms", "cms_digest", "cms_rsa",
           "page_load", "text", "claim", "lint"]
TOP_REGIONS = ["sig_derive", "xref_build", "reach", "cms", "page_load", "text", "claim", "lint"]
METRICS = ["r_opt_off", "r_opt_strict", "r_stock_strict", "lint_overhead"]


def latest(rows: list[dict], ok_only: bool = False) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        if ok_only and r.get("status") != "ok":
            continue
        prev = out.get(r.get("doc_id", ""))
        if prev is None or r.get("timestamp", "") >= prev.get("timestamp", ""):
            out[r.get("doc_id", "")] = r
    return out


def num(x):
    try:
        if x is None or str(x).strip() == "":
            return None
        return float(x)
    except (TypeError, ValueError):
        return None


def zkpdf_pins() -> dict[str, str]:
    pins: dict[str, Counter] = defaultdict(Counter)
    with gzip.open(ROOT / "results" / "raw" / "c2" / "c2-runs.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            try:
                cfg = json.loads(row["config"])
            except json.JSONDecodeError:
                continue
            b = cfg.get("build")
            sha = cfg.get("elf_sha256")
            if b and sha:
                pins[b][sha] += 1
    return {b: c.most_common(1)[0][0] for b, c in pins.items() if c}


def quantile(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1 - frac) + s[hi] * frac


def wquantile(vals: list[float], weights: list[float], q: float) -> float | None:
    """Weighted quantile, standard cumulative-weight definition."""
    pairs = sorted(zip(vals, weights), key=lambda p: p[0])
    total = sum(w for _v, w in pairs)
    if not pairs or total <= 0:
        return None
    target = q * total
    cum = 0.0
    for v, w in pairs:
        cum += w
        if cum >= target:
            return v
    return pairs[-1][0]


def stats(vals: list[float], weights: list[float] | None) -> dict:
    if not vals:
        return {"n": 0, "median": "", "p25": "", "p75": "", "iqr": "", "p10": "", "p90": ""}
    if weights is None:
        med, p25, p75 = quantile(vals, 0.5), quantile(vals, 0.25), quantile(vals, 0.75)
        p10, p90 = quantile(vals, 0.1), quantile(vals, 0.9)
    else:
        med, p25, p75 = (wquantile(vals, weights, q) for q in (0.5, 0.25, 0.75))
        p10, p90 = (wquantile(vals, weights, q) for q in (0.1, 0.9))
    return {"n": len(vals), "median": fmt(med), "p25": fmt(p25), "p75": fmt(p75),
            "iqr": fmt(None if p25 is None or p75 is None else p75 - p25),
            "p10": fmt(p10), "p90": fmt(p90)}


def fmt(x) -> str:
    if x is None:
        return ""
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.6g}"


def table(rows: list[dict], cols: list[str], headers: list[str]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return out


def main() -> int:
    docs = read_csv(WORK / "docs.csv")
    if not docs:
        print("run resolve.py first", file=sys.stderr)
        return 1
    # Phase 2 only: rows keyed by the current builds. Phase-1 pilot rows (older ELF/binary
    # sha256) are excluded even if they are the latest row for a document.
    plain_sha = sha256_file(ELF)
    prof_sha = sha256_file(ELF_PROF)
    native_sha = sha256_file(SPDF)

    def native_rows() -> list[dict]:
        out = []
        for r in read_csv(RAW / "native.csv"):
            try:
                cfg = json.loads(r.get("config", "{}"))
            except json.JSONDecodeError:
                continue
            if cfg.get("native_binary_sha256") == native_sha:
                out.append(r)
        return out

    def exec_rows(name: str, sha: str) -> list[dict]:
        return [r for r in read_csv(RAW / name) if r.get("elf_sha256") == sha]

    native = latest(native_rows())
    off = latest(exec_rows("exec-off.csv", plain_sha), ok_only=True)
    strict = latest(exec_rows("exec-strict.csv", plain_sha), ok_only=True)
    prof = latest(exec_rows("exec-prof.csv", prof_sha), ok_only=True)

    # zkPDF cycles, reused: one row per (corpus, doc_id, build).
    zk: dict[tuple[str, str, str], float] = {}
    for r in read_csv(DER / "c2-breakdown.csv"):
        v = num(r.get("cycles_total"))
        if v is not None:
            zk[(r["corpus"], r["doc_id"], r["build"])] = v
    pins = zkpdf_pins()
    pin_stock = pins.get("stock", "")
    pin_opt = pins.get("opt", "")

    eff_rows = []
    for d in docs:
        doc_id = d["doc_id"]
        corpus = d["corpus"]
        fbytes = int(d["file_bytes"])
        nat = native.get(doc_id, {})
        status = nat.get("status", "")
        spdf_status = "no_c2_claim" if status == "no_c2_claim" else (nat.get("code") or status)
        o = off.get(doc_id, {})
        s = strict.get(doc_id, {})
        p = prof.get(doc_id, {})
        z_stock = zk.get((corpus, doc_id, "stock"))
        z_opt = zk.get((corpus, doc_id, "opt"))
        c_off = num(o.get("cycles"))
        c_strict = num(s.get("cycles"))
        regions = {}
        try:
            regions = json.loads(p.get("regions_json", "{}")) if p else {}
        except json.JSONDecodeError:
            regions = {}
        row = {
            "corpus": corpus,
            "doc_id": doc_id,
            "publisher": d.get("publisher", ""),
            "weight_publisher": d.get("weight_publisher", ""),
            "file_bytes": fbytes,
            "size_bin5": bin5(fbytes),
            "size_bin3": bin3(fbytes),
            "spdf_status": spdf_status,
            "spdf_off": fmt(c_off),
            "spdf_strict": fmt(c_strict),
            "zkpdf_stock": fmt(z_stock),
            "zkpdf_opt": fmt(z_opt),
            "r_opt_off": fmt(c_off / z_opt) if c_off and z_opt else "",
            "r_opt_strict": fmt(c_strict / z_opt) if c_strict and z_opt else "",
            "r_stock_strict": fmt(c_strict / z_stock) if c_strict and z_stock else "",
            "lint_overhead": fmt(c_strict / c_off - 1) if c_strict and c_off else "",
            "zkpdf_elf_sha256_stock": pin_stock,
            "zkpdf_elf_sha256_opt": pin_opt,
        }
        for reg in REGIONS:
            row[f"spdf_prof_{reg}"] = fmt(num(regions.get(reg))) if regions else ""
        eff_rows.append(row)

    eff_cols = ["corpus", "doc_id", "publisher", "weight_publisher", "file_bytes", "size_bin5",
                "size_bin3", "spdf_status", "spdf_off", "spdf_strict"] + \
               [f"spdf_prof_{r}" for r in REGIONS] + \
               ["zkpdf_stock", "zkpdf_opt", "r_opt_off", "r_opt_strict", "r_stock_strict",
                "lint_overhead", "zkpdf_elf_sha256_stock", "zkpdf_elf_sha256_opt"]
    write_csv(DER / "h3-efficiency.csv", eff_cols, eff_rows)

    # Summary statistics per corpus × bin scheme × bin, unweighted and (D2) publisher-weighted.
    summary_rows = []
    md_lines = ["# H3' summary", "",
                "| pin | sha256 |", "|---|---|",
                f"| zkPDF stock ELF | `{pin_stock}` |",
                f"| zkPDF opt ELF | `{pin_opt}` |", ""]
    for corpus in ("D1", "D2"):
        for scheme, bins, key in (("size_bin3", BIN3, "size_bin3"),
                                  ("size_bin5", BIN5, "size_bin5")):
            md_lines += [f"## {corpus} — {scheme}", ""]
            md_rows = []
            for label, _lo, _hi in bins:
                subset = [r for r in eff_rows if r["corpus"] == corpus and r[key] == label]
                weights = None
                if corpus == "D2":
                    raw_w = [num(r["weight_publisher"]) or 0.0 for r in subset]
                    tot = sum(raw_w)
                    weights = [w / tot for w in raw_w] if tot > 0 else None
                for metric in METRICS:
                    vals = [num(r[metric]) for r in subset if num(r[metric]) is not None]
                    # Keep weights aligned to the rows that have this metric.
                    if corpus == "D2":
                        ww = [w for r, w in zip(subset, weights or [])
                              if num(r[metric]) is not None]
                        tot = sum(ww)
                        ww = [w / tot for w in ww] if tot > 0 else None
                    else:
                        ww = None
                    for weighting in (("unweighted",) if corpus == "D1" else ("unweighted", "weighted")):
                        st = stats(vals, ww if weighting == "weighted" else None)
                        counts_le = ""
                        counts_sp = ""
                        if metric == "r_opt_strict":
                            counts_le = str(sum(1 for v in vals if v <= 1.10))
                            # zkpdf_opt/spdf_strict >= 1.3
                            zs = []
                            for r in subset:
                                a, b = num(r["zkpdf_opt"]), num(r["spdf_strict"])
                                if a and b:
                                    zs.append(a / b)
                            counts_sp = str(sum(1 for v in zs if v >= 1.3))
                        srow = {"corpus": corpus, "bin_scheme": scheme, "bin": label,
                                "weighting": weighting, "metric": metric, **st,
                                "count_le_1_10": counts_le, "count_speedup_ge_1_3": counts_sp}
                        summary_rows.append(srow)
                        md_rows.append(srow)
            cols = ["bin", "weighting", "metric", "n", "median", "p25", "p75", "iqr", "p10",
                    "p90", "count_le_1_10", "count_speedup_ge_1_3"]
            heads = ["bin", "weighting", "metric", "n", "median", "p25", "p75", "IQR", "p10",
                     "p90", "n r_opt_strict<=1.10", "n zkpdf_opt/spdf_strict>=1.3"]
            md_lines += table(md_rows, cols, heads) + [""]
    write_csv(DER / "h3-summary.csv",
              ["corpus", "bin_scheme", "bin", "weighting", "metric", "n", "median", "p25",
               "p75", "iqr", "p10", "p90", "count_le_1_10", "count_speedup_ge_1_3"],
              summary_rows)
    (DER / "h3-summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Usability: SPDF vs zkPDF on the same claims.
    c2 = {}
    for line in open(ROOT / "results" / "raw" / "c2" / "native-claims.jsonl", encoding="utf-8"):
        r = json.loads(line)
        c2[r["sha256"]] = r
    diag = latest(read_csv(RAW / "native-diag.csv"))
    use_rows = []
    for corpus in ("D1", "D2"):
        sub = [d for d in docs if d["corpus"] == corpus]
        spdf_counts = Counter()
        for d in sub:
            nat = native.get(d["doc_id"], {})
            if d["claim_source"] != "c2":
                spdf_counts["no_c2_claim"] += 1
            elif nat.get("status") == "accept":
                spdf_counts["accept"] += 1
            else:
                spdf_counts[nat.get("code") or nat.get("status") or "missing"] += 1
        for cat, n in sorted(spdf_counts.items()):
            use_rows.append({"corpus": corpus, "source": "spdf", "category": cat, "count": n})
        zk_counts = Counter()
        for d in sub:
            r = c2.get(d["sha256"], {})
            if r.get("status") == "supported":
                zk_counts["supported"] += 1
            else:
                zk_counts[r.get("reject_class") or "missing"] += 1
        for cat, n in sorted(zk_counts.items()):
            use_rows.append({"corpus": corpus, "source": "zkpdf", "category": cat, "count": n})
        diag_counts = Counter()
        for d in sub:
            r = diag.get(d["doc_id"])
            if not r:
                continue
            key = f"text_S={r['substring_in_text_S']},ann={r['substring_in_annotation_text']},ws={r['substring_in_text_ws_free']}"
            diag_counts[key] += 1
        for cat, n in sorted(diag_counts.items()):
            use_rows.append({"corpus": corpus, "source": "spdf_diag", "category": cat, "count": n})
    write_csv(DER / "h3-usability.csv", ["corpus", "source", "category", "count"], use_rows)

    md = ["# Same-protocol usability", ""]
    for corpus in ("D1", "D2"):
        n = sum(1 for d in docs if d["corpus"] == corpus)
        md += [f"## {corpus} (n={n})", ""]
        for source in ("spdf", "zkpdf"):
            rows = [r for r in use_rows if r["corpus"] == corpus and r["source"] == source]
            md += [f"### {source}", ""]
            md += table(rows, ["category", "count"], ["category", "count"]) + [""]
        drows = [r for r in use_rows if r["corpus"] == corpus and r["source"] == "spdf_diag"]
        if drows:
            md += ["### native-diag (claim_mismatch)", ""]
            md += table(drows, ["category", "count"], ["booleans", "count"]) + [""]
    (DER / "h3-usability.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # Region cycles (profiling ELF), nested cms_* reported without subtraction.
    reg_rows = []
    for d in docs:
        p = prof.get(d["doc_id"])
        if not p:
            continue
        try:
            regions = json.loads(p.get("regions_json", "{}"))
        except json.JSONDecodeError:
            regions = {}
        if not regions:
            continue
        total = num(p.get("cycles"))
        top_sum = sum(num(regions.get(r)) or 0.0 for r in TOP_REGIONS)
        row = {"corpus": d["corpus"], "doc_id": d["doc_id"],
               "elf_sha256": p.get("elf_sha256", ""), "total": fmt(total)}
        for r in REGIONS:
            row[r] = fmt(num(regions.get(r)))
        row["other"] = fmt(None if total is None else total - top_sum)
        reg_rows.append(row)
    write_csv(DER / "h3-regions.csv",
              ["corpus", "doc_id", "elf_sha256", "total"] + REGIONS + ["other"], reg_rows)

    print(f"wrote h3-efficiency.csv ({len(eff_rows)} docs), h3-summary.csv ({len(summary_rows)} rows), "
          f"h3-usability.csv ({len(use_rows)} rows), h3-regions.csv ({len(reg_rows)} docs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
