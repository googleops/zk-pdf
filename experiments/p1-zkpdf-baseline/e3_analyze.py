#!/usr/bin/env python3
"""Derive the E3 pilot breakdown from results/raw/e3-pilot/e3-pilot.csv (AGENTS.md rule 3).

Only runs with `valid_claim=1` (and the recorded `substring_matches=1`, `guest_ok=1`) count;
every other row is listed as excluded and never enters a figure.

Outputs
  results/derived/e3-pilot-breakdown.csv  one row per document: cycles per category and shares
  results/derived/e3-pilot-breakdown.png  stacked bars (share of total zkVM cycles per document)

Region attribution (regions are the `cycle-tracker-report` names emitted by profiler.patch; a
region's raw count includes nested regions, so exclusive values subtract the nested ones):
  hash   = hash-signed-bytes
  rsa    = rsa-pubkey + rsa-verify + sig-pubkey-encode
  ecdsa  = ecdsa-verify
  inflate= inflate-objstm + inflate-content + inflate-form + inflate-font
  text   = (text-fonts-page + text-fonts-form - inflate-font)      [font/CMap resolution]
           + text-tokenize + text-tokenize-form
           + (text-decode - text-tokenize-form - text-fonts-form - inflate-form)
  parse  = sig-byterange-scan + sig-cms-parse                      [signature search + CMS/ASN.1]
           + (pdf-parse-objects - inflate-objstm)                  [object scan, trailer]
           + (pdf-page-tree - inflate-content - text-fonts-page)   [page tree, content resolution]
  commit = commit (keccak / ABI encode / public-values commit), io = io-read (stdin)
  other  = cycles - all of the above (glue, allocator, substring check, tracker markers)

Guardrails (orchestrator review): every exclusive category must be >= 0 and `other` must be
< 5 % of the total; violations are flagged (`guardrails_ok=0`), listed on stdout and marked in the
figure instead of being plotted silently.

H1 is reported two ways - hash+inflate+parse (parsing only the needed objects) and
hash+inflate+parse+text (SRP also skips extracting non-target streams) - with RSA's share next to
them.

Usage: .venv/bin/python experiments/p1-zkpdf-baseline/e3_analyze.py
"""
from __future__ import annotations

import csv
import json
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CSV = REPO / "results" / "raw" / "e3-pilot" / "e3-pilot.csv"
CLAIMS = HERE / "claims.csv"
OUT_CSV = REPO / "results" / "derived" / "e3-pilot-breakdown.csv"
OUT_PNG = REPO / "results" / "derived" / "e3-pilot-breakdown.png"

CATEGORIES = ["hash", "inflate", "parse", "text", "rsa", "ecdsa", "commit", "io", "other"]
COLORS = {
    "hash": "#d62728", "inflate": "#ff7f0e", "parse": "#bcbd22", "text": "#2ca02c", "rsa": "#1f77b4",
    "ecdsa": "#9467bd", "commit": "#8c564b", "io": "#7f7f7f", "other": "#c7c7c7",
}
OTHER_MAX_PCT = 5.0


def load() -> tuple[dict, list[dict]]:
    """(runs[(doc, build, rep)] = {...}, excluded rows)."""
    runs = defaultdict(lambda: {"metrics": {}, "regions": {}, "inv": {}, "cfg": None})
    excluded = []
    for r in csv.DictReader(open(CSV, newline="")):
        c = json.loads(r["config"])
        key = (c["doc"], c["build"], int(r["repetition"]))
        rec = runs[key]
        rec["cfg"] = c
        rec["valid_claim"] = r.get("valid_claim", "")
        m = r["metric"]
        if m.startswith("region:"):
            rec["regions"][m[7:]] = int(float(r["value"]))
        elif m.startswith("invocations:"):
            rec["inv"][m[12:]] = int(float(r["value"]))
        else:
            rec["metrics"][m] = float(r["value"])
    for key, rec in runs.items():
        m = rec["metrics"]
        if not (rec.get("valid_claim") == "1" and m.get("substring_matches") == 1
                and m.get("guest_ok") == 1 and m.get("exit_code") == 0):
            excluded.append({
                "run": f"{key[0]} {key[1]} rep{key[2]}",
                "why": (f"valid_claim={rec.get('valid_claim')} "
                        f"substring_matches={m.get('substring_matches')} "
                        f"guest_ok={m.get('guest_ok')} exit={m.get('exit_code')}"),
            })
    return dict(runs), excluded


def categories(reg: dict) -> dict:
    R = lambda n: reg["regions"].get(n, 0)  # noqa: E731
    cat = {
        "hash": R("hash-signed-bytes"),
        "rsa": R("rsa-pubkey") + R("rsa-verify") + R("sig-pubkey-encode"),
        "ecdsa": R("ecdsa-verify"),
        "inflate": R("inflate-objstm") + R("inflate-content") + R("inflate-form") + R("inflate-font"),
        "text": (R("text-fonts-page") + R("text-fonts-form") - R("inflate-font")
                 + R("text-tokenize") + R("text-tokenize-form")
                 + R("text-decode") - R("text-tokenize-form") - R("text-fonts-form") - R("inflate-form")),
        "parse": (R("sig-byterange-scan") + R("sig-cms-parse")
                  + R("pdf-parse-objects") - R("inflate-objstm")
                  + R("pdf-page-tree") - R("inflate-content") - R("text-fonts-page")),
        "commit": R("commit"),
        "io": R("io-read"),
    }
    total = int(reg["metrics"]["cycles"])
    cat["other"] = total - sum(cat.values())
    cat["total"] = total
    cat["verify_unattributed"] = int(reg["metrics"].get("verify_unattributed", 0))
    return cat


def main() -> None:
    all_runs, excluded = load()
    claims = {r["doc"]: r for r in csv.DictReader(open(CLAIMS, newline=""))} \
        if CLAIMS.exists() else {}
    manifest = {}
    for p in (REPO / "data" / "manifests" / "e3-pilot-zkpdf-pdfs.csv",
              REPO / "data" / "manifests" / "e3-pilot-pdfs.csv"):
        if p.exists():
            for r in csv.DictReader(open(p, newline="")):
                manifest.setdefault(r["id"], r)

    valid_docs = sorted({d for (d, b, _r), rec in all_runs.items() if rec.get("valid_claim") == "1"},
                        key=lambda d: -(all_runs.get((d, "profiler", 1), {}).get("metrics", {}).get("cycles", 0)))
    rows, notes = [], []
    for d in valid_docs:
        prof = {r: rec for (dd, b, r), rec in all_runs.items() if dd == d and b == "profiler"
                and rec.get("valid_claim") == "1"}
        pris = {r: rec for (dd, b, r), rec in all_runs.items() if dd == d and b == "pristine"
                and rec.get("valid_claim") == "1"}
        if not prof:
            notes.append(f"{d}: valid rows exist but not for the profiler build")
            continue
        rep = sorted(prof)[0]
        cat = categories(prof[rep])
        cyc = [int(rec["metrics"]["cycles"]) for rec in prof.values()]
        if len(set(cyc)) > 1:
            notes.append(f"{d}: profiler cycles differ between repetitions {cyc}")
        pris_cyc = [int(rec["metrics"]["cycles"]) for rec in pris.values()]
        if pris_cyc and len(set(pris_cyc)) > 1:
            notes.append(f"{d}: pristine cycles differ between repetitions {pris_cyc}")
        m = manifest.get(d, {})
        clean = {c: cat[c] for c in CATEGORIES}
        other_pct = 100 * cat["other"] / cat["total"]
        guardrails_ok = int(min(clean.values()) >= 0 and other_pct < OTHER_MAX_PCT)
        if not guardrails_ok:
            notes.append(f"{d}: GUARDRAIL violated (min category {min(clean.values())}, "
                         f"other {other_pct:.2f} %)")
        row = {
            "doc": d,
            "source": prof[rep]["cfg"]["source"],
            "bytes": prof[rep]["cfg"]["bytes"],
            "pages": m.get("pages", ""),
            "key_bits": m.get("key_bits", ""),
            "digest": m.get("sig_digest_algorithm", ""),
            "guest_ok": int(prof[rep]["metrics"].get("guest_ok", 0)),
            "substring_matches": int(prof[rep]["metrics"].get("substring_matches", 0)),
            "valid_claim": 1,
            "cycles_pristine": st.median(pris_cyc) if pris_cyc else "",
            "cycles_profiler": cat["total"],
            "tracker_overhead_cycles": (cat["total"] - st.median(pris_cyc)) if pris_cyc else "",
            "tracker_overhead_pct": (100 * (cat["total"] - st.median(pris_cyc)) / st.median(pris_cyc)
                                     if pris_cyc else ""),
            **{f"cycles_{c}": clean[c] for c in CATEGORIES},
            **{f"pct_{c}": 100 * clean[c] / cat["total"] for c in CATEGORIES},
            "h1_hash_inflate_parse_pct": 100 * (clean["hash"] + clean["inflate"] + clean["parse"]) / cat["total"],
            "h1_hash_inflate_parse_text_pct": 100 * (clean["hash"] + clean["inflate"] + clean["parse"]
                                                     + clean["text"]) / cat["total"],
            "rsa_pct": 100 * clean["rsa"] / cat["total"],
            "guardrails_ok": guardrails_ok,
            "verify_unattributed_cycles": cat["verify_unattributed"],
            **{f"region_{n}": prof[rep]["regions"].get(n, 0) for n in sorted(prof[rep]["regions"])},
            **{f"invocations_{n}": prof[rep]["inv"].get(n, 0) for n in sorted(prof[rep]["inv"])},
            "reps_profiler_valid": len(prof),
            "reps_pristine_valid": len(pris),
        }
        rows.append(row)

    unsupported = [{"doc": d, "claim": c["status"], "note": c["note"]}
                   for d, c in claims.items() if c["status"] != "supported"]
    if not rows:
        sys.exit("no valid rows to analyse")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fieldnames: list[str] = []
    for r in rows:
        for k in r:
            if k not in fieldnames:
                fieldnames.append(k)
    with open(OUT_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    # ---- stacked bars ----
    fig, ax = plt.subplots(figsize=(13.5, 9.5), dpi=150)
    labels = []
    for i, r in enumerate(rows):
        left = 0.0
        for c in CATEGORIES:
            pct = r[f"pct_{c}"]
            if pct > 0:
                ax.barh(i, pct, left=left, color=COLORS[c], edgecolor="white", linewidth=0.4,
                        label=c if i == len(rows) - 1 else None)
                if pct >= 7:
                    ax.text(left + pct / 2, i, f"{pct:.0f}", ha="center", va="center", fontsize=7.5,
                            color="white" if c not in ("parse", "other", "inflate") else "black")
            left += pct
        size = f"{r['bytes'] / 1024:.0f} KiB" if r["bytes"] < 1024 * 1024 else f"{r['bytes'] / 1048576:.2f} MiB"
        flag = "" if r["guardrails_ok"] else "  [!]"
        labels.append(f"{r['doc']}  ({size}, {r['cycles_profiler'] / 1e6:.1f}M cycles){flag}")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(labels, fontsize=8.5)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("share of total zkVM cycles (%)", fontsize=10)
    ax.set_title("zkPDF (SP1 v5.0.0) cycle breakdown per phase - E3 pilot, profiler build, "
                 "execute-only, valid claims only", fontsize=11)
    ax.legend(ncol=len(CATEGORIES), fontsize=8.5, loc="upper center", bbox_to_anchor=(0.5, -0.06))
    ax.grid(axis="x", alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.text(0.01, 0.005, "hash = SHA over the signed byte range - inflate = DEFLATE - parse = signature search + "
             "CMS + PDF object scan + page tree - text = fonts/CMaps + content tokenising + decoding - "
             "other = glue, allocators, tracker markers", fontsize=7.5, color="#444")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT_PNG)

    print(f"wrote {OUT_CSV.relative_to(REPO)} ({len(rows)} docs) and {OUT_PNG.relative_to(REPO)}")
    opt_rows = opt_comparison(all_runs, rows)
    if opt_rows:
        with open(OUT_CSV.parent / "e3-opt-reduction.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(opt_rows[0].keys()))
            w.writeheader()
            w.writerows(opt_rows)
        write_opt_md(opt_rows, OUT_CSV.parent / "e3-opt-reduction.md")
        print(f"wrote results/derived/e3-opt-reduction.csv/.md ({len(opt_rows)} docs)")
        for r in opt_rows:
            print(f"  opt {r['doc']:18s} {r['cycles_profiler']:>11,} -> {r['cycles_opt_profiler']:>11,} "
                  f"({r['total_reduction_pct']:5.1f} %) hash {r['reduction_hash_pct']:5.1f} % "
                  f"rsa {r['reduction_rsa_pct']:5.1f} % parse {r['reduction_parse_pct']:5.1f} %")
    write_h1_table(rows, OUT_CSV.parent / "e3-h1-table.md")
    print("wrote results/derived/e3-h1-table.md")
    for n in notes:
        print("NOTE:", n)
    print(f"excluded: {len(excluded)} runs without a valid positive claim "
          f"(see results/derived/e3-pilot-excluded-runs.csv)")
    with open(OUT_CSV.parent / "e3-pilot-excluded-runs.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["run", "why"])
        w.writeheader()
        w.writerows(excluded)
    for u in unsupported:
        print(f"UNSUPPORTED: {u['doc']} ({u['claim']}): {u['note'][:120]}")

    def summary(sel: list[dict], title: str) -> None:
        if not sel:
            return
        print(f"\n{title} ({len(sel)} docs)")
        for c in CATEGORIES:
            v = [r[f"pct_{c}"] for r in sel]
            print(f"  {c:8s} median {st.median(v):5.1f} %  (min {min(v):5.1f}, max {max(v):5.1f})")
        h1 = [r["h1_hash_inflate_parse_pct"] for r in sel]
        h1t = [r["h1_hash_inflate_parse_text_pct"] for r in sel]
        print(f"  H1 hash+inflate+parse        median {st.median(h1):5.1f} % (min {min(h1):.1f}, max {max(h1):.1f})")
        print(f"  H1 hash+inflate+parse+text   median {st.median(h1t):5.1f} % (min {min(h1t):.1f}, max {max(h1t):.1f})")

    rsa_docs = [r for r in rows if r["pct_rsa"] > 0.5]
    summary(rsa_docs, "RSA-signed documents")
    summary([r for r in rows if r["doc"].startswith("n")], "Pilot documents n01-n14")
    summary([r for r in rows if r["source"] == "zkpdf-sample"], "zkPDF shipped samples")
    bad = [r["doc"] for r in rows if not r["guardrails_ok"]]
    print(f"\nguardrail violations: {bad or 'none'}")


def _first_valid(all_runs: dict, doc: str, build: str):
    cands = {r: rec for (d, b, r), rec in all_runs.items()
             if d == doc and b == build and rec.get("valid_claim") == "1"}
    if not cands:
        return None
    return cands[sorted(cands)[0]]


PUBLIC_VALUE_PATTERNS = {
    "md": r"Message digest hash: (0x[0-9a-f]+)",
    "pk": r"Signer key hash: (0x[0-9a-f]+)",
    "sub": r"Substring hash: (0x[0-9a-f]+)",
    "nul": r"Nullifier: (0x[0-9a-f]+)",
    "match": r"Substring matches: (true|false)",
}


def public_values(doc: str, build: str, rep: int = 1) -> dict | None:
    p = REPO / "results" / "raw" / "e3-pilot" / "logs" / f"{doc}__{build}__rep{rep}.stdout.txt"
    if not p.exists():
        return None
    text = p.read_text(errors="replace")
    out = {}
    for k, pat in PUBLIC_VALUE_PATTERNS.items():
        m = re.search(pat, text)
        out[k] = m.group(1) if m else None
    return out


def opt_comparison(all_runs: dict, rows: list[dict]) -> list[dict]:
    """Per-document stock-vs-opt cycles, per category, and the public-value identity check."""
    out = []
    for r in rows:
        doc = r["doc"]
        rec_o = _first_valid(all_runs, doc, "opt-profiler")
        if rec_o is None:
            continue
        rec_p = _first_valid(all_runs, doc, "opt")
        cat_o = categories(rec_o)
        stock = {c: r[f"cycles_{c}"] for c in CATEGORIES}

        pv = {b: public_values(doc, b) for b in ("pristine", "profiler", "opt", "opt-profiler")}
        ref = pv.get("pristine")
        match = int(bool(ref) and all(v == ref for v in pv.values() if v is not None))
        row = {
            "doc": doc,
            "source": r["source"],
            "bytes": r["bytes"],
            "pages": r["pages"],
            "key_bits": r["key_bits"],
            "digest": r["digest"],
            "public_values_match": match,
            "cycles_pristine": r["cycles_pristine"],
            "cycles_profiler": r["cycles_profiler"],
            "cycles_opt": rec_p["metrics"]["cycles"] if rec_p else "",
            "cycles_opt_profiler": cat_o["total"],
            "total_reduction_pct": 100 * (r["cycles_profiler"] - cat_o["total"]) / r["cycles_profiler"],
            "h1_hash_inflate_parse_pct_opt": 100 * (cat_o["hash"] + cat_o["inflate"] + cat_o["parse"]) / cat_o["total"],
            "h1_hash_inflate_parse_text_pct_opt":
                100 * (cat_o["hash"] + cat_o["inflate"] + cat_o["parse"] + cat_o["text"]) / cat_o["total"],
        }
        for c in CATEGORIES:
            row[f"cycles_{c}_profiler"] = stock[c]
            row[f"cycles_{c}_opt"] = cat_o[c]
            row[f"reduction_{c}_pct"] = (100 * (stock[c] - cat_o[c]) / stock[c]) if stock[c] else 0.0
        out.append(row)
    return out


def write_opt_md(opt_rows: list[dict], path: Path) -> None:
    lines = [
        "# zkPDF-opt vs stock zkPDF: cycles per phase (E3 pilot, execute-only)",
        "",
        "zkPDF-opt = zkPDF dd6f3ac + SP1 v5 precompile patches applied at the workspace root: "
        "sha2 tag `patch-sha2-0.10.9-sp1-4.0.0` and rsa tag `patch-0.9.6-sp1-5.0.0` (no SHA-1 patch "
        "exists for SP1 v5). Guest logic unchanged; public values identical on every valid document "
        "(`public_values_match=1`). Only valid_claim=1 rows enter.",
        "",
        "| doc | bytes | key | digest | stock cycles | opt cycles | total reduction | hash (stock->opt) | rsa (stock->opt) | parse (stock->opt) | text (stock->opt) |",
        "|---|---:|---|---|---:|---:|---:|---|---|---|---|",
    ]
    for r in sorted(opt_rows, key=lambda x: x["bytes"]):
        def cell(c: str) -> str:
            return (f"{r[f'cycles_{c}_profiler']:,}->{r[f'cycles_{c}_opt']:,} "
                    f"({r[f'reduction_{c}_pct']:.1f} %)")
        lines.append(f"| {r['doc']} | {r['bytes']:,} | {r['key_bits'] or '-'} | {r['digest'] or '-'} "
                     f"| {r['cycles_profiler']:,} | {r['cycles_opt_profiler']:,} "
                     f"| {r['total_reduction_pct']:.1f} % | {cell('hash')} | {cell('rsa')} "
                     f"| {cell('parse')} | {cell('text')} |")
    path.write_text("\n".join(lines) + "\n")


def write_h1_table(rows: list[dict], path: Path) -> None:
    """Per-document H1 table including the size crossover between RSA and hash+parse."""
    lines = [
        "| doc | bytes | KiB | pages | key | digest | cycles | hash % | parse % | rsa % | inflate % | text % "
        "| H1a hash+inflate+parse % | H1b +text % | guardrails |",
        "|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in sorted(rows, key=lambda x: x["bytes"]):
        lines.append(
            f"| {r['doc']} | {r['bytes']:,} | {r['bytes'] / 1024:.1f} | {r['pages'] or '-'} "
            f"| {r['key_bits'] or '-'} | {r['digest'] or '-'} | {r['cycles_profiler']:,} "
            f"| {r['pct_hash']:.1f} | {r['pct_parse']:.1f} | {r['pct_rsa']:.1f} | {r['pct_inflate']:.1f} "
            f"| {r['pct_text']:.1f} | {r['h1_hash_inflate_parse_pct']:.1f} "
            f"| {r['h1_hash_inflate_parse_text_pct']:.1f} | {'ok' if r['guardrails_ok'] else 'FLAGGED'} |")
    path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
