#!/usr/bin/env python3
"""Regenerate paper/numbers.tex from results/derived and results/raw.

Usage (repo root):
    python3 paper/gen_numbers.py            # check only; write numbers-check.md; exit 1 on mismatch
    python3 paper/gen_numbers.py --write    # rewrite numbers.tex, then verify the written file
    python3 paper/gen_numbers.py --results /path/to/results

The default results root is this checkout's `results/`.  If the H6/E5 inputs are not present
there and `SPDF_FALLBACK_RESULTS` names a results directory, the script uses that fallback;
`--results` overrides either choice.

Every non-pending macro is computed from a named machine-readable source.  A macro whose
value cannot be reproduced is reported in paper/numbers-check.md and is never edited by hand;
--write applies the computed value and records the old -> new change as a finding.

\\pending{...} macros stay pending until the derived artifact named in paper/CLAIMS.md §1
exists.  Macros without a machine-readable source are listed as `manual: <reason>`.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import statistics
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MAIN_RESULTS = (Path(os.environ["SPDF_FALLBACK_RESULTS"])
                if "SPDF_FALLBACK_RESULTS" in os.environ else None)
RESULTS = ROOT / "results"
D = RESULTS / "derived"
R = RESULTS / "raw"
M = ROOT / "data" / "manifests"
NUMBERS = HERE / "numbers.tex"
CHECK = HERE / "numbers-check.md"

MACRO_LINE = re.compile(r"^\\newcommand\{\\(\w+)\}\{(.*)\}(?:\s*%(.*))?$")


def default_results() -> Path:
    """Prefer the local tree, but use main's merged results when H3/H6/E5 are absent."""
    def complete(root: Path) -> bool:
        return ((root / "derived" / "h3-efficiency.csv").is_file()
                and (root / "raw" / "c3-lint").is_dir()
                and (root / "derived" / "e5-agreement.md").is_file())
    if complete(RESULTS):
        return RESULTS
    if MAIN_RESULTS is not None and complete(MAIN_RESULTS):
        return MAIN_RESULTS
    return RESULTS


def set_results(root: Path) -> None:
    global RESULTS, D, R
    RESULTS = root
    D = root / "derived"
    R = root / "raw"


# ------------------------------------------------------------------ helpers
def read_csv(path: Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def tex_int(n: int) -> str:
    """3240 -> 3{,}240 (LaTeX thousands separator)."""
    return f"{n:,}".replace(",", "{,}")


def _dec(x: float, places: int) -> str:
    q = Decimal(1).scaleb(-places)
    return str(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))


def pct(x: float, places: int = 0) -> str:
    return _dec(x, places) + r"\%"


def ratio(a: int, b: int) -> str:
    return f"{tex_int(a)}/{tex_int(b)}"


def median(values) -> float:
    return statistics.median(list(values))


# ------------------------------------------------------------------ sources
def n_d1() -> tuple[str, str]:
    n = len(read_csv(M / "d1.csv"))
    return tex_int(n), "data/manifests/d1.csv: data rows"


def n_d2_rows() -> tuple[str, str]:
    n = len(read_csv(M / "d2.csv"))
    return tex_int(n), "data/manifests/d2.csv: data rows"


def n_d2() -> tuple[str, str]:
    n = len(read_csv(M / "c2-d2-docs.csv"))
    return tex_int(n), "data/manifests/c2-d2-docs.csv: rows (unique sha256)"


def d3_items_by_variant() -> dict[str, int]:
    return {r["variant"]: int(r["items"]) for r in read_csv(D / "d3-summary.csv")}


def n_d3() -> tuple[str, str]:
    n = sum(d3_items_by_variant().values())
    return tex_int(n), "results/derived/d3-summary.csv: sum(items)"


def n_d3_adapt() -> tuple[str, str]:
    n = len(read_csv(R / "e7a" / "zkpdf-native-adaptive.csv"))
    return tex_int(n), "results/raw/e7a/zkpdf-native-adaptive.csv: data rows"


def n_d3_all() -> tuple[str, str]:
    n = sum(d3_items_by_variant().values()) + len(read_csv(R / "e7a" / "zkpdf-native-adaptive.csv"))
    return tex_int(n), "results/derived/d3-summary.csv sum(items) + results/raw/e7a/zkpdf-native-adaptive.csv rows"


def n_isazz() -> tuple[str, str]:
    n = len(read_csv(R / "e7d" / "zkpdf-upstream-isa1zz.csv"))
    return tex_int(n), "results/raw/e7d/zkpdf-upstream-isa1zz.csv: data rows"


def n_sha1_d2() -> tuple[str, str]:
    rows = read_csv(M / "c2-d2-docs.csv")
    n1 = sum(1 for r in rows if r["hash_alg"] == "sha1")
    return pct(100 * n1 / len(rows), 1), \
        "data/manifests/c2-d2-docs.csv: hash_alg=sha1 / rows (171 unique documents)"


def n_sha1_d2_frac() -> tuple[str, str]:
    rows = read_csv(M / "c2-d2-docs.csv")
    n1 = sum(1 for r in rows if r["hash_alg"] == "sha1")
    return ratio(n1, len(rows)), \
        "data/manifests/c2-d2-docs.csv: hash_alg=sha1 count / rows (171 unique documents)"


def ltv_counts() -> tuple[int, int]:
    rows = read_csv(M / "c2-d2-docs.csv")
    n = sum(1 for r in rows if r["post_signature_content"] != "none")
    return n, len(rows)


def n_ltv() -> tuple[str, str]:
    a, b = ltv_counts()
    return ratio(a, b), "data/manifests/c2-d2-docs.csv: post_signature_content != none"


def p_ltv() -> tuple[str, str]:
    a, b = ltv_counts()
    return pct(100 * a / b, 1), "data/manifests/c2-d2-docs.csv: post_signature_content != none / rows"


def e7c_rows() -> list[dict]:
    return read_csv(D / "e7c-binding-summary.csv")


def e7c_upstream() -> dict:
    return next(r for r in e7c_rows() if r["system"] == "zkpdf-upstream")


def zkpdf_accept() -> tuple[str, str]:
    return tex_int(int(e7c_upstream()["accept"])), "results/derived/e7c-binding-summary.csv: system=zkpdf-upstream, accept"


def zkpdf_fooled() -> tuple[str, str]:
    return tex_int(int(e7c_upstream()["fooled"])), "results/derived/e7c-binding-summary.csv: system=zkpdf-upstream, fooled"


def zkpdf_hidden() -> tuple[str, str]:
    row = e7c_upstream()
    items = d3_items_by_variant()
    a = int(row["D3-SH-H1"]) + int(row["D3-SH-R1"])
    b = items["D3-SH-H1"] + items["D3-SH-R1"]
    return ratio(a, b), "results/derived/e7c-binding-summary.csv: zkpdf-upstream D3-SH-H1 + D3-SH-R1; denominator from d3-summary.csv items"


def ziren_bug() -> tuple[str, str]:
    row = next(r for r in e7c_rows() if r["system"] == "ziren")
    a = int(row["D3-ISA-4"])
    b = d3_items_by_variant()["D3-ISA-4"]
    return ratio(a, b), "results/derived/e7c-binding-summary.csv: system=ziren, D3-ISA-4; denominator from d3-summary.csv items"


def prevalence(group: str) -> tuple[int, int]:
    rows = read_csv(D / "e7e-d2-variant-prevalence.csv")
    row = next(r for r in rows if r["group"] == group and r["key"] == "all")
    return int(row["met"]), int(row["n"])


def swa_struct() -> tuple[str, str]:
    a, b = prevalence("swa2z_structural")
    return ratio(a, b), "results/derived/e7e-d2-variant-prevalence.csv: swa2z_structural, met/n"


def swa_sig() -> tuple[str, str]:
    a, b = prevalence("swa2z_zkpdf_met")
    return ratio(a, b), "results/derived/e7e-d2-variant-prevalence.csv: swa2z_zkpdf_met, met/n"


def isa_real() -> tuple[str, str]:
    a, b = prevalence("isa_precondition_met")
    return ratio(a, b), "results/derived/e7e-d2-variant-prevalence.csv: isa_precondition_met, met/n"


def isa_synth() -> tuple[str, str]:
    rows = read_csv(R / "e7d" / "zkpdf-upstream-isa1zz.csv")
    a = sum(1 for r in rows if r["accept"] == "True")
    return ratio(a, len(rows)), "results/raw/e7d/zkpdf-upstream-isa1zz.csv: accept=True rows / rows"


def h1_cross() -> tuple[str, str]:
    row = next(r for r in read_csv(D / "c2-h1p-crossover.csv")
               if r["build"] == "stock" and r["corpus"] == "D1")
    kib = Decimal(row["crossover_bytes"]) / Decimal(1024)
    return f"{_dec(kib, 0)}~KiB", "results/derived/c2-h1p-crossover.csv: build=stock corpus=D1 crossover_bytes / 1024"


def h1_cross_ci() -> tuple[str, str]:
    text = (D / "c2-h1p.md").read_text()
    m = re.search(r"^\| stock \| D1 \| \d+ \| increasing \| upward at \d+ KiB \| (\d+)–(\d+) KiB \|", text, re.M)
    if not m:
        raise RuntimeError("c2-h1p.md: crossover CI row not found")
    return f"[{m.group(1)}--{m.group(2)}]~KiB", "results/derived/c2-h1p.md: 'Crossover (share = 60%)' table, stock/D1 bootstrap 95% CI"


def text_share(build: str) -> tuple[str, str]:
    rows = read_csv(D / "c2-category-shares.csv")
    row = next(r for r in rows if r["corpus"] == "D2" and r["build"] == build and r["category"] == "text")
    return pct(float(row["median_pct"]), 0), f"results/derived/c2-category-shares.csv: corpus=D2 build={build} category=text median_pct"


def opt_red(corpus: str) -> tuple[str, str]:
    rows = read_csv(D / "c2-stock-vs-opt.csv")
    q = [float(r["total_reduction_pct"]) for r in rows if r["corpus"] == corpus]
    return pct(median(q), 1), f"results/derived/c2-stock-vs-opt.csv: corpus={corpus} total_reduction_pct median"


def model_mape_d1() -> tuple[str, str]:
    rows = read_csv(D / "c2-model-metrics.csv")
    vals = {}
    for build in ("stock", "opt"):
        row = next(r for r in rows
                   if r["build"] == build and r["model"] == "additive" and r["method"] == "ols")
        vals[build] = float(row["mape_test"])
    lo, hi = sorted(int(_dec(v, 0)) for v in vals.values())
    return f"{lo}--{hi}\\%", "results/derived/c2-model-metrics.csv: model=additive method=ols mape_test (stock 3.3, opt 5.1)"


def model_mape_d2() -> tuple[str, str]:
    rows = read_csv(D / "c2-model-metrics.csv")
    row = next(r for r in rows
               if r["build"] == "stock" and r["model"] == "additive" and r["method"] == "ols")
    return f"\\textasciitilde {_dec(float(row['d2_mape']), 0)}\\%", "results/derived/c2-model-metrics.csv: build=stock model=additive method=ols d2_mape"


def zkpdf_native_support() -> tuple[str, str]:
    rows = [r for r in read_jsonl(R / "c2" / "native-claims.jsonl") if r["corpus"] == "D2"]
    a = sum(1 for r in rows if r["status"] == "supported")
    return ratio(a, len(rows)), "results/raw/c2/native-claims.jsonl: corpus=D2 status=supported / rows"


def zkpdf_run_ok() -> tuple[str, str]:
    docs = set()
    with gzip.open(R / "c2" / "c2-runs.csv.gz", "rt", newline="") as f:
        for r in csv.DictReader(f):
            if r["metric"] == "cycles":
                cfg = json.loads(r["config"])
                if cfg["corpus"] == "D2":
                    docs.add(cfg["doc_id"])
    total = len([r for r in read_jsonl(R / "c2" / "native-claims.jsonl") if r["corpus"] == "D2"])
    return ratio(len(docs), total), "results/raw/c2/c2-runs.csv.gz: corpus=D2 doc_ids with cycles / D2 rows in native-claims.jsonl"


def e2_value(system: str, metric: str, config: str) -> int:
    rows = [r for r in read_csv(D / "e2-sota-summary.csv")
            if r["system"] == system and r["metric"] == metric and r["config"] == config]
    if not rows:
        raise RuntimeError(f"e2-sota-summary.csv: no row {system}/{metric}/{config}")
    return int(max(rows, key=lambda r: r["timestamp"])["value"])


def x509_cycles() -> tuple[str, str]:
    return tex_int(e2_value("zk-x509", "sp1_cycles", "RSA-2048 (full disclosure)")), \
        "results/derived/e2-sota-summary.csv: zk-x509, RSA-2048 (full disclosure), sp1_cycles"


def zkemail_r1cs() -> tuple[str, str]:
    return tex_int(e2_value("zk-email-circom", "r1cs_constraints", "SCALE-MIN 384/256 Groth16")), \
        "results/derived/e2-sota-summary.csv: zk-email-circom, SCALE-MIN 384/256 Groth16, r1cs_constraints"


def zkemail_gates() -> tuple[str, str]:
    return tex_int(e2_value("zk-email-noir", "gates", "SCALE-MIN 384/256 UltraHonk")), \
        "results/derived/e2-sota-summary.csv: zk-email-noir, SCALE-MIN 384/256 UltraHonk, gates"


def aadhaar_r1cs() -> tuple[str, str]:
    return tex_int(e2_value("anon-aadhaar", "r1cs_constraints", "aadhaar-verifier")), \
        "results/derived/e2-sota-summary.csv: anon-aadhaar, aadhaar-verifier, r1cs_constraints"


def gate_a() -> tuple[str, str]:
    rows = [r for r in read_csv(R / "c3" / "gate-a-d1.csv") if r["hash_policy"] == "legacy-sha1"]
    docs = {}
    for r in rows:
        docs.setdefault(r["doc_id"], []).append(int(r["accepted"]))
    a = sum(1 for v in docs.values() if all(v))
    return ratio(a, len(docs)), "results/raw/c3/gate-a-d1.csv: hash_policy=legacy-sha1, documents with all claims accepted / documents"


def gate_b() -> tuple[str, str]:
    rows = read_csv(R / "c3" / "gate-b-d3.csv")
    expected_code = {
        "D3-CTRL-1": "accept",
        "D3-SWA-1": "sig_object_not_dict",
        "D3-SWA-2": "byte_range_shape",
        "D3-SWA-2z": "byte_range_shape",
        "D3-USF-1": "byte_range_missing",
        "D3-USF-2": "byte_range_shape",
    }
    ok = 0
    for r in rows:
        expected = expected_code.get(r["variant"], "claim_mismatch")
        if r["variant"] in ("D3-SH-H1", "D3-SH-R1"):
            expected = "lint_rejected" if r["lint"] == "strict" else "accept"
        if r["value"] == expected and int(r["accepted"]) == (1 if expected == "accept" else 0):
            ok += 1
    return ratio(ok, len(rows)), "results/raw/c3/gate-b-d3.csv: rows whose verdict equals the expected code (accept / claim_mismatch / range / lint)"


def gate_c_rows() -> tuple[list[dict], list[dict]]:
    rows = read_csv(R / "c3" / "gate-c-d2.csv")
    return [r for r in rows if r["hash_policy"] == "legacy-sha1"], \
           [r for r in rows if r["hash_policy"] == "strict"]


def gate_c_primary() -> tuple[str, str]:
    leg, _ = gate_c_rows()
    return ratio(sum(int(r["accepted"]) for r in leg), len(leg)), \
        "results/raw/c3/gate-c-d2.csv: hash_policy=legacy-sha1, accepted / documents"


def gate_c_in_scope() -> tuple[str, str]:
    leg, _ = gate_c_rows()
    q = [r for r in leg if int(r["in_scope_available"]) == 1]
    return ratio(sum(int(r["in_scope_accepted"]) for r in q), len(q)), \
        "results/raw/c3/gate-c-d2.csv: legacy-sha1, in_scope_available=1, in_scope_accepted / rows"


def gate_c_weighted() -> tuple[str, str]:
    leg, _ = gate_c_rows()
    q = [r for r in leg if int(r["in_scope_available"]) == 1]
    num = sum(float(r["weight_publisher"]) * int(r["in_scope_accepted"]) for r in q)
    den = sum(float(r["weight_publisher"]) for r in q)
    return pct(100 * num / den, 1), \
        "results/raw/c3/gate-c-d2.csv: legacy-sha1 in-scope, publisher-weighted in_scope_accepted"


def gate_c_strict() -> tuple[str, str]:
    _, strict = gate_c_rows()
    q = [r for r in strict if int(r["in_scope_available"]) == 1]
    return ratio(sum(int(r["in_scope_accepted"]) for r in q), len(q)), \
        "results/raw/c3/gate-c-d2.csv: hash_policy=strict, in_scope_available=1, in_scope_accepted / rows"


def annot_only() -> tuple[str, str]:
    leg, _ = gate_c_rows()
    a = sum(1 for r in leg if int(r["primary_in_annotation"]) == 1 and int(r["in_scope_available"]) == 0)
    return ratio(a, len(leg)), \
        "results/raw/c3/gate-c-d2.csv: legacy-sha1, primary_in_annotation=1 and in_scope_available=0 / documents"


def mojibake() -> tuple[str, str]:
    leg, _ = gate_c_rows()
    n = sum(1 for r in leg
            if int(r["in_scope_available"]) == 1 and int(r["in_scope_accepted"]) == 0)
    return tex_int(n), "results/raw/c3/gate-c-d2.csv: legacy-sha1 in-scope false rejects (in_scope_available=1, in_scope_accepted=0)"


def gate_d() -> tuple[str, str]:
    rows = read_csv(R / "c3" / "gate-d-native-guest.csv")
    return ratio(sum(int(r["equal"]) for r in rows), len(rows)), \
        "results/raw/c3/gate-d-native-guest.csv: equal=1 / rows"


def gate_d_cycles_median() -> tuple[str, str]:
    rows = read_csv(R / "c3" / "gate-d-native-guest.csv")
    vals = [int(r["cycles"]) for r in rows]
    return tex_int(int(_dec(statistics.median(vals), 0))), \
        "results/raw/c3/gate-d-native-guest.csv: cycles median (n=40; c3-gate-d-native-guest.md reports the upper median 13,898,503)"


def gate_d_cycles_note() -> tuple[str, str]:
    rows = read_csv(R / "c3" / "gate-d-native-guest.csv")
    return f"n={len(rows)}", "results/raw/c3/gate-d-native-guest.csv: row count"


def _lint_by_doc(path: Path) -> dict[str, dict]:
    by: dict[str, dict] = {}
    for r in read_csv(path):
        by.setdefault(r["doc_id"], {})[r["policy"]] = r
    return by


def lint_frr() -> tuple[str, str]:
    d1_base: set[str] = set()
    d1_fr: set[str] = set()
    for name in ("c3-lint-d1-substring.csv", "c3-lint-d1-field-gpa.csv"):
        for doc, by in _lint_by_doc(R / "c3-lint" / name).items():
            if by["off"]["verdict"] == "accept":
                d1_base.add(doc)
                if by["strict"]["verdict"] == "lint_rejected":
                    d1_fr.add(doc)
    d2_base: set[str] = set()
    d2_fr: set[str] = set()
    for doc, by in _lint_by_doc(R / "c3-lint" / "c3-lint-d2.csv").items():
        if by["off"]["verdict"] == "accept":
            d2_base.add(doc)
            if by["strict"]["verdict"] == "lint_rejected":
                d2_fr.add(doc)
    return (f"{tex_int(len(d1_fr))}/{tex_int(len(d1_base))} (D1) and "
            f"{tex_int(len(d2_fr))}/{tex_int(len(d2_base))} (D2)"), \
        "results/raw/c3-lint/c3-lint-d1-{substring,field-gpa}.csv + c3-lint-d2.csv: lint=off accept and lint=strict lint_rejected"


def lint_detect() -> tuple[str, str]:
    by = _lint_by_doc(R / "c3-lint" / "c3-lint-d3-sh.csv")
    variants = {}
    for r in read_csv(R / "c3-lint" / "c3-lint-d3-sh.csv"):
        variants[r["doc_id"]] = r["variant"]
    base = [d for d, p in by.items()
            if p["off"]["verdict"] == "accept" and variants[d] in ("D3-SH-H1", "D3-SH-R1")]
    hit = [d for d in base if by[d]["strict"]["verdict"] == "lint_rejected"]
    return ratio(len(hit), len(base)), \
        "results/raw/c3-lint/c3-lint-d3-sh.csv: D3-SH-H1/D3-SH-R1, lint=off accept and lint=strict lint_rejected"


def _e5_section_pairs(section: str) -> dict[str, tuple[int, int]]:
    """(exact_norm, n) for every pair in one agreement section of e5-agreement.md."""
    text = (D / "e5-agreement.md").read_text()
    heading = f"## {section} agreement"
    if heading not in text:
        raise RuntimeError(f"e5-agreement.md: no section {heading!r}")
    body = text.split(heading, 1)[1].split("\n## ", 1)[0]
    out = {}
    for line in body.splitlines():
        m = re.match(r"^\| `([^`]+)` \| (\d+) \| (\d+) \(", line)
        if m:
            out[m.group(1)] = (int(m.group(3)), int(m.group(2)))
    if not out:
        raise RuntimeError(f"e5-agreement.md: no pair rows in {heading!r}")
    return out


def _e5_ratio(section: str, pair: str) -> tuple[str, str]:
    exact, n = _e5_section_pairs(section)[pair]
    return ratio(exact, n), f"results/derived/e5-agreement.md: {section} agreement, pair {pair}, exact_norm/n"


def diff_d1_exact() -> tuple[str, str]:
    return _e5_ratio("D1", "spdf:mupdf")


def diff_d2_exact() -> tuple[str, str]:
    return _e5_ratio("D2", "spdf:mupdf")


def diff_d2_raw() -> tuple[str, str]:
    return _e5_ratio("D2", "spdf:poppler_raw")


def diff_agree_text() -> tuple[str, str]:
    return (r"\diffDOneExact{} (D1) and \diffDTwoExact{} (D2) exact page-1 agreement with MuPDF",
            "composite of diffDOneExact and diffDTwoExact")


# ---------------------------------------------------------------- H3' efficiency
def sig2(x: float) -> str:
    """Two significant digits, half-up (4.02072 -> 4.0, 0.06537 -> 0.065)."""
    if x == 0:
        return "0"
    d = Decimal(str(x))
    q = Decimal(1).scaleb(d.adjusted() - 1)
    return format(d.quantize(q, rounding=ROUND_HALF_UP), "f")


def h3_rows() -> list[dict]:
    return read_csv(D / "h3-efficiency.csv")


def h3_both() -> list[dict]:
    return [r for r in h3_rows() if r["spdf_strict"] and r["zkpdf_opt"]]


def _f(r: dict, col: str) -> float:
    return float(r[col])


def _h3_median(rows: list[dict], col: str) -> float:
    vals = [float(r[col]) for r in rows if r[col]]
    return statistics.median(vals)


def h3_n() -> tuple[str, str]:
    return tex_int(len(h3_both())), "results/derived/h3-efficiency.csv: rows with spdf_strict and zkpdf_opt"


def h3_leq() -> tuple[str, str]:
    rows = h3_both()
    k = sum(1 for r in rows if _f(r, "r_opt_strict") <= 1.10)
    return ratio(k, len(rows)), \
        "results/derived/h3-efficiency.csv: rows with spdf_strict and zkpdf_opt, r_opt_strict <= 1.10 / n"


def h3_exceed_max_kb() -> tuple[str, str]:
    rows = [r for r in h3_both() if _f(r, "r_opt_strict") > 1.10]
    kb = max(_f(r, "file_bytes") / 1000 for r in rows)
    return f"{_dec(kb, 0)} KB", \
        "results/derived/h3-efficiency.csv: max file_bytes/1000 among r_opt_strict > 1.10"


def h3_small_median() -> tuple[str, str]:
    rows = [r for r in h3_rows() if r["corpus"] == "D1" and r["size_bin5"] == "<32 KiB"]
    return sig2(_h3_median(rows, "r_opt_strict")), \
        "results/derived/h3-efficiency.csv: D1 size_bin5=<32 KiB, median r_opt_strict"


def h3_small_max() -> tuple[str, str]:
    vals = [_f(r, "r_opt_strict") for r in h3_rows() if r["r_opt_strict"]]
    return sig2(max(vals)), "results/derived/h3-efficiency.csv: max r_opt_strict over all non-empty rows"


def h3_d1_large() -> tuple[str, str]:
    rows = [r for r in h3_rows() if r["corpus"] == "D1" and r["size_bin3"] == ">=250 KB"]
    return sig2(_h3_median(rows, "r_opt_strict")), \
        "results/derived/h3-efficiency.csv: D1 size_bin3=>=250 KB, median r_opt_strict"


def h3_d2_large() -> tuple[str, str]:
    rows = [r for r in h3_rows() if r["corpus"] == "D2" and r["size_bin3"] == ">=250 KB"]
    return sig2(_h3_median(rows, "r_opt_strict")), \
        "results/derived/h3-efficiency.csv: D2 size_bin3=>=250 KB, median r_opt_strict (unweighted)"


def h3_d2_large_w() -> tuple[str, str]:
    row = next(r for r in read_csv(D / "h3-summary.csv")
               if r["corpus"] == "D2" and r["bin_scheme"] == "size_bin3" and r["bin"] == ">=250 KB"
               and r["weighting"] == "weighted" and r["metric"] == "r_opt_strict")
    return sig2(float(row["median"])), \
        "results/derived/h3-summary.csv: D2 size_bin3=>=250 KB weighted r_opt_strict median"


def _h3_large_frac(corpus: str) -> tuple[str, str]:
    rows = [r for r in h3_both() if r["corpus"] == corpus and r["size_bin3"] == ">=250 KB"]
    k = sum(1 for r in rows if _f(r, "zkpdf_opt") / _f(r, "spdf_strict") >= 1.3)
    return ratio(k, len(rows)), \
        f"results/derived/h3-efficiency.csv: {corpus} size_bin3=>=250 KB, zkpdf_opt/spdf_strict >= 1.3 / n"


def h3_d1_large_frac() -> tuple[str, str]:
    return _h3_large_frac("D1")


def h3_d2_large_frac() -> tuple[str, str]:
    return _h3_large_frac("D2")


def _h3_all_median(corpus: str) -> tuple[str, str]:
    rows = [r for r in h3_rows() if r["corpus"] == corpus and r["r_opt_strict"]]
    return sig2(_h3_median(rows, "r_opt_strict")), \
        f"results/derived/h3-efficiency.csv: {corpus} all rows, median r_opt_strict"


def h3_d1_all() -> tuple[str, str]:
    return _h3_all_median("D1")


def h3_d2_all() -> tuple[str, str]:
    return _h3_all_median("D2")


def _lint_ovh(corpus: str) -> tuple[str, str]:
    rows = [r for r in h3_rows() if r["corpus"] == corpus and r["lint_overhead"]]
    pct_value = 100 * _h3_median(rows, "lint_overhead")
    return sig2(pct_value) + r"\%", \
        f"results/derived/h3-efficiency.csv: {corpus} rows with lint_overhead, median x 100"


def lint_ovh_d1() -> tuple[str, str]:
    return _lint_ovh("D1")


def lint_ovh_d2() -> tuple[str, str]:
    return _lint_ovh("D2")


def lint_ovh_max() -> tuple[str, str]:
    vals = [_f(r, "lint_overhead") for r in h3_rows() if r["lint_overhead"]]
    return sig2(100 * max(vals)) + r"\%", \
        "results/derived/h3-efficiency.csv: max lint_overhead over non-empty rows x 100"


def spdf_rescued_rows() -> list[dict]:
    return [r for r in h3_rows()
            if r["corpus"] == "D2" and r["spdf_strict"] and not r["zkpdf_opt"]]


def spdf_rescued() -> tuple[str, str]:
    return tex_int(len(spdf_rescued_rows())), \
        "results/derived/h3-efficiency.csv: D2 rows with spdf_strict set and zkpdf_opt empty"


def spdf_rescued_max_cyc() -> tuple[str, str]:
    rows = spdf_rescued_rows()
    return f"{_dec(max(_f(r, 'spdf_strict') for r in rows) / 1e6, 0)}M", \
        "results/derived/h3-efficiency.csv: max spdf_strict among rescued D2 rows / 1e6"


def _latest_per_doc(rows: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        doc = r["doc_id"]
        if doc not in out or r["timestamp"] > out[doc]["timestamp"]:
            out[doc] = r
    return out


def spdf_rescued_max_wall() -> tuple[str, str]:
    ids = {r["doc_id"] for r in spdf_rescued_rows()}
    rows = [r for r in read_csv(R / "h3" / "exec-strict.csv")
            if r["elf_sha256"].startswith("50e0f1de") and r["doc_id"] in ids]
    return f"{_dec(max(_f(r, 'wall_s') for r in rows), 0)} s", \
        "results/raw/h3/exec-strict.csv: rescued D2 docs, Phase-2 ELF 50e0f1de, max wall_s"


def spdf_ctwo_accept() -> tuple[str, str]:
    latest = _latest_per_doc([r for r in read_csv(R / "h3" / "native.csv") if r["corpus"] == "D2"])
    k = sum(1 for r in latest.values() if r["status"] == "accept")
    return ratio(k, len(latest)), \
        "results/raw/h3/native.csv: D2 latest run per doc, status=accept / docs"


def spdf_ctwo_ws() -> tuple[str, str]:
    latest_native = _latest_per_doc([r for r in read_csv(R / "h3" / "native.csv") if r["corpus"] == "D2"])
    cm = {doc for doc, r in latest_native.items() if r["code"] == "claim_mismatch"}
    latest_diag = _latest_per_doc(read_csv(R / "h3" / "native-diag.csv"))
    rows = [r for doc, r in latest_diag.items() if doc in cm]
    k = sum(1 for r in rows if r["substring_in_text_ws_free"] == "1")
    return ratio(k, len(rows)), \
        "results/raw/h3/native-diag.csv: D2 claim_mismatch docs (latest run), substring_in_text_ws_free=1 / rows"


def spdf_max_rss_mb() -> tuple[str, str]:
    rows = [r for r in read_csv(R / "h3" / "exec-strict.csv")
            if r["elf_sha256"].startswith("50e0f1de")]
    mb = max(int(r["peak_rss_kb"]) for r in rows) / 1024
    return tex_int(int(_dec(mb, 0))) + " MB", \
        "results/raw/h3/exec-strict.csv: Phase-2 ELF 50e0f1de, max peak_rss_kb/1024"


def h3_overhead() -> tuple[str, str]:
    return r"\hThreeLeq{}", "composite of hThreeLeq"


def h3_speedup() -> tuple[str, str]:
    return r"\hThreeDOneLarge{} (D1) and \hThreeDTwoLarge{} (D2)", \
        "composite of hThreeDOneLarge and hThreeDTwoLarge"


def spdf_sh_binding() -> tuple[str, str]:
    rows = [r for r in read_csv(R / "c3" / "gate-b-d3.csv")
            if r["variant"] in ("D3-SH-H1", "D3-SH-R1") and r["lint"] == "off"]
    return ratio(sum(int(r["accepted"]) for r in rows), len(rows)), \
        "results/raw/c3/gate-b-d3.csv: D3-SH-H1/D3-SH-R1 lint=off, accepted / rows"


def spdf_sh_lint() -> tuple[str, str]:
    rows = [r for r in read_csv(R / "c3" / "gate-b-d3.csv")
            if r["variant"] in ("D3-SH-H1", "D3-SH-R1") and r["lint"] == "strict"]
    return ratio(sum(int(r["accepted"]) for r in rows), len(rows)), \
        "results/raw/c3/gate-b-d3.csv: D3-SH-H1/D3-SH-R1 lint=strict, accepted / rows"


def n_runnable() -> tuple[str, str]:
    return tex_int(len(e7c_rows())), "results/derived/e7c-binding-summary.csv: data rows (runnable implementations)"


# ---------------------------------------------------------------- H4 proving (paper-grade)
# Paper-grade rows are shipped in results/raw/prove/runs.csv; pilot and smoke rows are
# load- or scope-contaminated.
SPDF = "spdf"
ZKPDF_OPT = "zkpdf_opt"


def prove_rows() -> list[dict]:
    return [r for r in read_csv(R / "prove" / "runs.csv") if r["timing_class"] == "paper"]


def _prove_ok(system: str) -> list[dict]:
    return [r for r in prove_rows() if r["system"] == system and r["status"] == "ok"]


def _prove_timeout_rows() -> list[dict]:
    return [r for r in prove_rows() if r["system"] == ZKPDF_OPT and r["status"] == "timeout"]


def _prove_spdf_on_timeout() -> list[dict]:
    docs = {r["doc_id"] for r in _prove_timeout_rows()}
    return [r for r in prove_rows() if r["system"] == SPDF and r["doc_id"] in docs]


def _round_int(x: float) -> str:
    return tex_int(int(_dec(x, 0)))


def _prove_rss_gib(r: dict) -> float:
    return float(r["peak_rss_kb"]) / 1048576


def _prove_pairs() -> list[tuple[dict, dict]]:
    by: dict[str, dict[str, dict]] = {}
    for r in prove_rows():
        if r["status"] == "ok" and r["system"] in (SPDF, ZKPDF_OPT):
            by.setdefault(r["doc_id"], {})[r["system"]] = r
    return [(d[SPDF], d[ZKPDF_OPT]) for d in by.values() if SPDF in d and ZKPDF_OPT in d]


def prove_spdf_min() -> tuple[str, str]:
    return _round_int(min(float(r["prove_s"]) for r in _prove_ok(SPDF))), \
        "results/raw/prove/runs.csv: system=spdf status=ok timing_class=paper, min prove_s"


def prove_spdf_max() -> tuple[str, str]:
    return _round_int(max(float(r["prove_s"]) for r in _prove_ok(SPDF))), \
        "results/raw/prove/runs.csv: system=spdf status=ok timing_class=paper, max prove_s"


def prove_spdf_rss_min() -> tuple[str, str]:
    return _round_int(min(_prove_rss_gib(r) for r in _prove_ok(SPDF))), \
        "results/raw/prove/runs.csv: system=spdf status=ok timing_class=paper, min peak_rss_kb/1048576"


def prove_spdf_rss_max() -> tuple[str, str]:
    return _round_int(max(_prove_rss_gib(r) for r in _prove_ok(SPDF))), \
        "results/raw/prove/runs.csv: system=spdf status=ok timing_class=paper, max peak_rss_kb/1048576"


def prove_ratio_min() -> tuple[str, str]:
    return _dec(min(float(z["prove_s"]) / float(s["prove_s"]) for s, z in _prove_pairs()), 1), \
        "results/raw/prove/runs.csv: paper docs with both status=ok, min zkpdf_opt/spdf prove_s"


def prove_ratio_max() -> tuple[str, str]:
    return _dec(max(float(z["prove_s"]) / float(s["prove_s"]) for s, z in _prove_pairs()), 1), \
        "results/raw/prove/runs.csv: paper docs with both status=ok, max zkpdf_opt/spdf prove_s"


def prove_zk_rss_max() -> tuple[str, str]:
    rows = [r for r in prove_rows() if r["system"] == ZKPDF_OPT and r["status"] in ("ok", "timeout")]
    return _round_int(max(_prove_rss_gib(r) for r in rows)), \
        "results/raw/prove/runs.csv: system=zkpdf_opt status in {ok,timeout} timing_class=paper, max peak_rss_kb/1048576"


def prove_timeouts() -> tuple[str, str]:
    return tex_int(len(_prove_timeout_rows())), \
        "results/raw/prove/runs.csv: system=zkpdf_opt status=timeout timing_class=paper, row count"


def prove_cap_min() -> tuple[str, str]:
    caps = {int(json.loads(r["config"])["timeout_s"]) for r in _prove_timeout_rows()}
    if len(caps) != 1:
        raise ValueError(f"zkPDF-opt timeout rows disagree on config.timeout_s: {sorted(caps)}")
    return _round_int(caps.pop() / 60), \
        "results/raw/prove/runs.csv: zkPDF-opt status=timeout, config.timeout_s/60"


def prove_spdf_on_timeout_min() -> tuple[str, str]:
    return _round_int(min(float(r["prove_s"]) for r in _prove_spdf_on_timeout())), \
        "results/raw/prove/runs.csv: system=spdf on docs where zkpdf_opt timed out, min prove_s"


def prove_spdf_on_timeout_max() -> tuple[str, str]:
    return _round_int(max(float(r["prove_s"]) for r in _prove_spdf_on_timeout())), \
        "results/raw/prove/runs.csv: system=spdf on docs where zkpdf_opt timed out, max prove_s"


def verify_max() -> tuple[str, str]:
    rows = [r for r in prove_rows() if r["status"] == "ok"]
    return sig2(max(float(r["verify_s"]) for r in rows)), \
        "results/raw/prove/runs.csv: status=ok timing_class=paper, max verify_s (2 s.f.)"


def proof_mb_min() -> tuple[str, str]:
    rows = [r for r in prove_rows() if r["status"] == "ok"]
    return sig2(min(float(r["proof_bytes"]) for r in rows) / 1e6), \
        "results/raw/prove/runs.csv: status=ok timing_class=paper, min proof_bytes/1e6 (2 s.f.)"


def proof_mb_max() -> tuple[str, str]:
    rows = [r for r in prove_rows() if r["status"] == "ok"]
    return sig2(max(float(r["proof_bytes"]) for r in rows) / 1e6), \
        "results/raw/prove/runs.csv: status=ok timing_class=paper, max proof_bytes/1e6 (2 s.f.)"


def prove_time() -> tuple[str, str]:
    return r"\proveSpdfMin{}--\proveSpdfMax{}~s", "composite of proveSpdfMin and proveSpdfMax"


def prove_mem() -> tuple[str, str]:
    return r"\proveSpdfRssMin{}--\proveSpdfRssMax{}~GiB", \
        "composite of proveSpdfRssMin and proveSpdfRssMax"


# ------------------------------------------------------------------ registry
# name -> (function, source comment).  None = manual / pending, handled below.
SPECS = {
    "nDOne": n_d1,
    "nDTwoRows": n_d2_rows,
    "nDTwo": n_d2,
    "nDThree": n_d3,
    "nDThreeAdapt": n_d3_adapt,
    "nDThreeAll": n_d3_all,
    "nISAzz": n_isazz,
    "nSHAoneDTwo": n_sha1_d2,
    "nSHAoneDTwoFrac": n_sha1_d2_frac,
    "nLTV": n_ltv,
    "pLTV": p_ltv,
    "zkpdfAccept": zkpdf_accept,
    "zkpdfFooled": zkpdf_fooled,
    "zkpdfHidden": zkpdf_hidden,
    "zirenBug": ziren_bug,
    "swaPrecondStruct": swa_struct,
    "swaPrecondSig": swa_sig,
    "isaRealDocs": isa_real,
    "isaSynth": isa_synth,
    "hOneCross": h1_cross,
    "hOneCrossCI": h1_cross_ci,
    "textShareStock": lambda: text_share("stock"),
    "textShareOpt": lambda: text_share("opt"),
    "optRedDOne": lambda: opt_red("D1"),
    "optRedDTwo": lambda: opt_red("D2"),
    "modelMapeDOne": model_mape_d1,
    "modelMapeDTwo": model_mape_d2,
    "zkpdfSupport": zkpdf_native_support,
    "zkpdfRunOK": zkpdf_run_ok,
    "xFiveNineCycles": x509_cycles,
    "zkemailRics": zkemail_r1cs,
    "zkemailNoir": zkemail_gates,
    "aadhaarRics": aadhaar_r1cs,
    "gateA": gate_a,
    "gateB": gate_b,
    "gateCinScope": gate_c_in_scope,
    "gateCweighted": gate_c_weighted,
    "gateCprimary": gate_c_primary,
    "gateCstrict": gate_c_strict,
    "gateD": gate_d,
    "spdfShBinding": spdf_sh_binding,
    "spdfShLint": spdf_sh_lint,
    "annotOnly": annot_only,
    "mojibakeFR": mojibake,
    "nRunnable": n_runnable,
    "gateDcycMedian": gate_d_cycles_median,
    "gateDcycNote": gate_d_cycles_note,
    "lintFRR": lint_frr,
    "lintDetect": lint_detect,
    "diffDOneExact": diff_d1_exact,
    "diffDTwoExact": diff_d2_exact,
    "diffDTwoExactRaw": diff_d2_raw,
    "diffAgree": diff_agree_text,
    "hThreeN": h3_n,
    "hThreeLeq": h3_leq,
    "hThreeExceedMaxKB": h3_exceed_max_kb,
    "hThreeSmallMedian": h3_small_median,
    "hThreeSmallMax": h3_small_max,
    "hThreeDOneLarge": h3_d1_large,
    "hThreeDTwoLarge": h3_d2_large,
    "hThreeDTwoLargeW": h3_d2_large_w,
    "hThreeDOneLargeFrac": h3_d1_large_frac,
    "hThreeDTwoLargeFrac": h3_d2_large_frac,
    "hThreeDOneAll": h3_d1_all,
    "hThreeDTwoAll": h3_d2_all,
    "lintOvhDOne": lint_ovh_d1,
    "lintOvhDTwo": lint_ovh_d2,
    "lintOvhMax": lint_ovh_max,
    "spdfRescued": spdf_rescued,
    "spdfRescuedMaxCyc": spdf_rescued_max_cyc,
    "spdfRescuedMaxWall": spdf_rescued_max_wall,
    "spdfCtwoAccept": spdf_ctwo_accept,
    "spdfCtwoWs": spdf_ctwo_ws,
    "spdfMaxRssMB": spdf_max_rss_mb,
    "hThreeOverhead": h3_overhead,
    "hThreeSpeedup": h3_speedup,
    "proveSpdfMin": prove_spdf_min,
    "proveSpdfMax": prove_spdf_max,
    "proveSpdfRssMin": prove_spdf_rss_min,
    "proveSpdfRssMax": prove_spdf_rss_max,
    "proveRatioMin": prove_ratio_min,
    "proveRatioMax": prove_ratio_max,
    "proveZkRssMax": prove_zk_rss_max,
    "proveTimeouts": prove_timeouts,
    "proveCapMin": prove_cap_min,
    "proveSpdfOnTimeoutMin": prove_spdf_on_timeout_min,
    "proveSpdfOnTimeoutMax": prove_spdf_on_timeout_max,
    "verifyMax": verify_max,
    "proofMBMin": proof_mb_min,
    "proofMBMax": proof_mb_max,
    "proveTime": prove_time,
    "proveMem": prove_mem,
}

# Values the task spec says to expect; differences are reported, never corrected.
EXPECT = {
    "hThreeN": "409",
    "hThreeLeq": "378/409",
    "hThreeExceedMaxKB": "212 KB",
    "hThreeSmallMedian": "1.2",
    "hThreeSmallMax": "2.7",
    "hThreeDOneLarge": "0.41",
    "hThreeDTwoLarge": "0.069",
    "hThreeDTwoLargeW": "0.17",
    "hThreeDOneLargeFrac": "133/133",
    "hThreeDTwoLargeFrac": "80/82",
    "hThreeDOneAll": "0.55",
    "hThreeDTwoAll": "0.17",
    "lintOvhDOne": r"0.47\%",
    "lintOvhDTwo": r"0.07\%",
    "lintOvhMax": r"4.0\%",
    "spdfRescued": "17",
    "spdfRescuedMaxCyc": "301M",
    "spdfRescuedMaxWall": "17 s",
    "spdfCtwoAccept": "126/171",
    "spdfCtwoWs": "23/23",
    "spdfMaxRssMB": r"1{,}122 MB",
    "proveSpdfMin": "557",
    "proveSpdfMax": "1{,}063",
    "proveSpdfRssMin": "50",
    "proveSpdfRssMax": "59",
    "proveRatioMin": "1.6",
    "proveRatioMax": "1.8",
    "proveZkRssMax": "64",
    "proveTimeouts": "2",
    "proveCapMin": "30",
    "proveSpdfOnTimeoutMin": "1{,}013",
    "proveSpdfOnTimeoutMax": "1{,}063",
    "verifyMax": "0.098",
    "proofMBMin": "1.3",
    "proofMBMax": "1.5",
}

MANUAL = {
    "nForks": {"reason": "e7c-report.md prose only: 20 public forks surveyed; no machine-readable fork census in results/",
               "value": "20"},
    "nRejectCodes": {"reason": "spdf-core/src/error.rs and logs/c3-report.md state 59 typed codes; no results/ artifact",
                     "value": "59"},
    "lintFRRBefore": {"reason": "logs/c3-lint-report.md Table 2 (pre-Q28): D1 1,440/3,240 and D2 30/131; c3-lint-false-reject.csv has no pre-fix columns",
                      "value": r"1{,}440/3{,}240 (D1) and 30/131 (D2)"},
}

# New macros written after an existing anchor macro (name, anchor).  anchor=None -> tail block.
NEW_MACROS = [
    ("nSHAoneDTwoFrac", "nSHAoneDTwo"),
    ("gateDcycNote", "gateDcycMedian"),
    ("lintFRRBefore", "lintFRR"),
    ("diffDOneExact", "diffAgree"),
    ("diffDTwoExact", "diffAgree"),
    ("diffDTwoExactRaw", "diffAgree"),
] + [(name, None) for name in (
    "hThreeN", "hThreeLeq", "hThreeExceedMaxKB", "hThreeSmallMedian", "hThreeSmallMax",
    "hThreeDOneLarge", "hThreeDTwoLarge", "hThreeDTwoLargeW", "hThreeDOneLargeFrac",
    "hThreeDTwoLargeFrac", "hThreeDOneAll", "hThreeDTwoAll", "lintOvhDOne", "lintOvhDTwo",
    "lintOvhMax", "spdfRescued", "spdfRescuedMaxCyc", "spdfRescuedMaxWall",
    "spdfCtwoAccept", "spdfCtwoWs", "spdfMaxRssMB",
)]

# Pending macros and the derived artifact that would unblock them (CLAIMS.md §1).
PENDING: dict[str, Path] = {}


def parse_numbers() -> tuple[list[str], list[dict]]:
    lines = NUMBERS.read_text().splitlines()
    records = []
    for i, line in enumerate(lines):
        m = MACRO_LINE.match(line)
        if m:
            records.append({"line": i, "name": m.group(1), "value": m.group(2),
                            "comment": (m.group(3) or "").strip()})
    return lines, records


def evaluate(records: list[dict]) -> list[dict]:
    known = {r["name"] for r in records}
    all_records = list(records)
    for name, anchor in NEW_MACROS:
        if name not in known:
            all_records.append({"line": None, "name": name, "value": "", "comment": "",
                                "anchor": anchor, "new": True})
    out = []
    for rec in all_records:
        name = rec["name"]
        item = dict(rec)
        if rec["value"].startswith("\\pending{") and name not in SPECS and name not in MANUAL:
            item["status"] = "PENDING"
            item["computed"] = rec["value"]
            item["source"] = rec["comment"]
            blocker = PENDING.get(name)
            item["note"] = (f"derived source {blocker} exists; implement the macro"
                            if blocker and blocker.exists() else "")
        elif name in MANUAL:
            spec = MANUAL[name]
            item["status"] = "MANUAL"
            item["computed"] = rec["value"] or spec["value"]
            item["value"] = rec["value"] or spec["value"]
            item["source"] = "manual: " + spec["reason"]
        elif name in SPECS:
            try:
                value, source = SPECS[name]()
            except Exception as exc:  # a source changed or vanished: report, never guess
                item["status"] = "ERROR"
                item["computed"] = rec["value"]
                item["source"] = f"{name}: computation failed: {exc}"
                out.append(item)
                continue
            item["computed"] = value
            item["source"] = source
            if rec.get("new"):
                item["status"] = "NEW"
            else:
                item["status"] = "OK" if value == rec["value"] else "MISMATCH"
        else:
            item["status"] = "UNREGISTERED"
            item["computed"] = rec["value"]
            item["source"] = "no generator registered"
        out.append(item)
    return out


def write_report(items: list[dict], wrote: bool, post: list[dict] | None) -> None:
    bad_status = ("MISMATCH", "ERROR", "UNREGISTERED", "NEW")
    bad = [x for x in items if x["status"] in bad_status]
    lines = ["# numbers.tex regeneration check", "",
             f"Command: `python3 paper/gen_numbers.py{' --write' if wrote else ''}`  ",
             f"Results root: `{RESULTS}`  ",
             f"Macros: {len(items)}; mismatches before write: {len(bad)}; "
             f"manual: {sum(x['status'] == 'MANUAL' for x in items)}; "
             f"pending: {sum(x['status'] == 'PENDING' for x in items)}.", "",
             "`OK` = the computed value equals the value in numbers.tex. `MISMATCH` = the source "
             "disagrees; the old and regenerated values are both shown and the change is a finding. "
             "`NEW` = macro not yet in the file. `MANUAL` = no machine-readable source; the value is "
             "left untouched. `PENDING` = experiment has not produced the derived artifact named in "
             "CLAIMS.md §1.", "",
             "| Macro | Status | Current | Regenerated | Source |", "|---|---|---|---|---|"]
    for x in items:
        cur = (x["value"] or "—").replace("|", "\\|")
        new = x["computed"].replace("|", "\\|")
        src = x["source"].replace("|", "\\|")
        lines.append(f"| `{x['name']}` | {x['status']} | `{cur}` | `{new}` | {src} |")
    lines += ["", "## Findings", ""]
    if not bad:
        lines.append("No mismatches against the current file.")
    for x in bad:
        cur = x["value"] or "(absent)"
        lines.append(f"- **{x['status']} `{x['name']}`**: current `{cur}`, source gives "
                     f"`{x['computed']}`. Source: {x['source']}.")
    for x in items:
        if x["status"] == "MANUAL":
            lines.append(f"- **manual `{x['name']}`**: {MANUAL[x['name']]['reason']}. "
                         f"Kept at `{x['value']}`.")
    exp_diff = [(x, EXPECT[x["name"]]) for x in items
                if x["name"] in EXPECT and x["computed"] != EXPECT[x["name"]]]
    lines += ["", "## Expected vs computed (paper-tooling-3 and -4 specs)", "",
              f"Checked {len(EXPECT)} expectations; **{len(exp_diff)} differ**. Computed values are "
              "kept as-is."]
    if not exp_diff:
        lines.append("No differences.")
    for x, exp in exp_diff:
        lines.append(f"- `{x['name']}`: expected `{exp}`, computed `{x['computed']}`. "
                     f"Source: {x['source']}.")
    # standing notes that are findings even when the value matches
    gd = read_csv(R / "c3" / "gate-d-native-guest.csv")
    vals = [int(r["cycles"]) for r in gd]
    lines.append(f"- **median definition `gateDcycMedian`**: results/raw/c3/gate-d-native-guest.csv has "
                 f"n={len(vals)}; the true median is {statistics.median(vals)}, written as "
                 f"{_dec(statistics.median(vals), 0)}. results/derived/c3-gate-d-native-guest.md reports "
                 f"the upper middle value {sorted(vals)[len(vals) // 2]}, which is the value the macro "
                 f"held before this generator was first run; the generator uses the true median.")
    lines.append("- **note `hOneCrossCI`**: the bootstrap interval is not stored as a CSV column; it is parsed "
                 "from the generated table in c2-h1p.md.")
    lines.append("- **note `modelMapeDOne`**: 3--5\\% is the round-off of the additive OLS 20\\% holdout "
                 "MAPE (3.3\\% stock, 5.1\\% opt) in c2-model-metrics.csv.")
    lines.append("- **note `lintFRRBefore`**: pre-Q28 counts are a narrative table in "
                 "logs/c3-lint-report.md, not columns in c3-lint-false-reject.csv.")
    if post is not None:
        left = [x for x in post if x["status"] in bad_status]
        lines += ["", "## Verification after --write", "",
                  f"Re-read numbers.tex and recomputed every macro: {len(left)} mismatches remain."]
        for x in left:
            lines.append(f"- `{x['name']}`: `{x['value']}` vs `{x['computed']}`")
    lines.append("")
    CHECK.write_text("\n".join(lines))


def render_macro(name: str, body: str, source: str) -> str:
    return f"\\newcommand{{\\{name}}}{{{body}}}  % {source}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true", help="rewrite numbers.tex and verify it")
    ap.add_argument("--results", type=Path, default=None,
                    help="results root (default: local results/, else the merged main tree)")
    args = ap.parse_args()
    set_results(args.results or default_results())

    lines, records = parse_numbers()
    items = evaluate(records)
    bad_status = ("MISMATCH", "ERROR", "UNREGISTERED", "NEW")
    bad = [x for x in items if x["status"] in bad_status]

    post = None
    if args.write:
        new_lines = list(lines)
        for x in items:
            if x.get("new"):
                continue
            if x["status"] in ("OK", "MISMATCH") and x["name"] in SPECS:
                new_lines[x["line"]] = render_macro(x["name"], x["computed"], x["source"])
            elif x["status"] == "MANUAL":
                new_lines[x["line"]] = render_macro(
                    x["name"], x["value"], "manual: " + MANUAL[x["name"]]["reason"])
        head = 0
        while head < len(new_lines) and new_lines[head].startswith("%"):
            head += 1
        new_lines[0:head] = [
            "% Numbers used in the manuscript. ONE macro per number, each with its source.",
            "% Generated by paper/gen_numbers.py; do not hand-edit.",
            "% Run: python3 paper/gen_numbers.py --write   (check: drop --write)",
            "% Macros whose experiment has not run expand to \\pending{...}; never fill them by estimate.",
        ]
        new_lines = ["% ---------------- Lint, differential, and pending ----------------"
                     if l.strip() == "% ---------------- Pending ----------------" else l
                     for l in new_lines]
        # insert macros that did not exist yet, after their anchor or at the tail
        groups: dict[str, list[str]] = {}
        tail: list[str] = []
        for x in items:
            if x.get("new") and x["status"] in ("NEW", "MANUAL", "OK", "MISMATCH"):
                body = x["value"] if x["status"] == "MANUAL" else x["computed"]
                source = ("manual: " + MANUAL[x["name"]]["reason"]) if x["status"] == "MANUAL" else x["source"]
                line = render_macro(x["name"], body, source)
                if x.get("anchor"):
                    groups.setdefault(x["anchor"], []).append(line)
                else:
                    tail.append(line)
        rebuilt: list[str] = []
        for line in new_lines:
            rebuilt.append(line)
            m = MACRO_LINE.match(line)
            if m and m.group(1) in groups:
                rebuilt.extend(groups[m.group(1)])
        if tail:
            rebuilt += ["", "% ---------------- H3' efficiency (SPDF vs zkPDF-opt) ----------------"]
            rebuilt += tail
        NUMBERS.write_text("\n".join(rebuilt) + "\n")
        _, new_records = parse_numbers()
        post = evaluate(new_records)

    write_report(items, args.write, post)
    for x in items:
        if x["status"] in bad_status:
            print(f"{x['status']}: {x['name']}: {x['value'] or '(absent)'} -> {x['computed']}  [{x['source']}]")
    print(f"{len(items)} macros; {len(bad)} mismatch(es); report {CHECK.relative_to(ROOT)}")
    if post is not None:
        left = [x for x in post if x["status"] in bad_status]
        print(f"after write: {len(left)} mismatch(es)")
        return 1 if left else 0
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
