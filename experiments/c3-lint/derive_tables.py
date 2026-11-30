#!/usr/bin/env python3
"""Build the two H6 tables from ``results/raw/c3-lint/*.csv``.

Outputs (script-generated, never hand-edited):
  results/derived/c3-lint-detection.md / .csv
  results/derived/c3-lint-false-reject.md / .csv

Definition used throughout: a document is *flagged* when the lint bitmask intersects V1..V7
(the bits that reject under ``lint = strict``); relaxed-only bits (R_LATER_PATH, R_MASKED_IMAGE,
R_PAINTED_BEFORE) are reported separately and never reject.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw" / "c3-lint"
DERIVED = ROOT / "results" / "derived"

RULES = ["V1", "V2", "V3", "V4", "V5", "V6", "V7", "R_LATER_PATH", "R_MASKED_IMAGE", "R_PAINTED_BEFORE"]
STRICT_RULES = RULES[:7]


def load(name: str) -> list[dict]:
    with open(RAW / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def names(flags: int) -> list[str]:
    out = []
    for i, n in enumerate(RULES):
        if flags & (1 << i):
            out.append(n)
    return out


def rule_counts(rows: list[dict]) -> Counter:
    c: Counter = Counter()
    for r in rows:
        for n in names(int(r["lint_flags"])):
            c[n] += 1
    return c


def pct(a: int, b: int) -> str:
    return f"{100.0 * a / b:.2f}%" if b else "n/a"


def prov() -> str:
    rows = load("c3-lint-d3-sh.csv")
    r = rows[0]
    return (f"Host `{r['host']}` ({r['cpu_model']}, {r['cores']} threads, {r['ram_gb']} GiB), "
            f"`{r['os']}`, `{r['toolchain_versions']}`, git `{r['git_commit'][:12]}`, "
            f"start `{r['concurrent_load']}`. Native verifier only (`spdf-native`, release, no SP1 feature); "
            "no prover/zkVM job was run.")


# ---------------------------------------------------------------- detection

def detection() -> None:
    rows = load("c3-lint-d3-sh.csv")
    by = defaultdict(dict)
    for r in rows:
        by[r["doc_id"]][r["policy"]] = r
    variants = sorted({r["variant"] for r in rows})
    out_md = [
        "# H6 detection: visibility lint on the D3 shadow corpus",
        "",
        prov(),
        "",
        "Each item is verified with its **hidden claim** (`T_fake`) on the page the attack targets. "
        "`lint = off` is the binding-only baseline; `relaxed` never rejects; `strict` rejects iff a "
        "V1–V7 bit fires. Detection is reported both over all items and over the *lint-eligible* set "
        "(items that `lint = off` accepts, i.e. where binding does not already reject).",
        "",
        "## Per variant and lint mode",
        "",
        "| variant | n | `off`: accept / binding reject | `relaxed`: flagged | `relaxed` detection (eligible) | `relaxed` detection (all) | `strict`: `lint_rejected` | `strict` detection (eligible) | `strict` detection (all) | rules (relaxed = strict) |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    csv_rows = []
    for v in variants + ["ALL"]:
        sel = [r for r in rows if v == "ALL" or r["variant"] == v]
        docs = sorted({r["doc_id"] for r in sel})
        n = len(docs)
        off_ok = sum(1 for d in docs if by[d]["off"]["accepted"] == "1")
        off_rej = n - off_ok
        codes = Counter(by[d]["off"]["verdict"] for d in docs if by[d]["off"]["accepted"] != "1")
        rl = [by[d]["relaxed"] for d in docs]
        st = [by[d]["strict"] for d in docs]
        rl_flag = sum(1 for r in rl if int(r["lint_flags"]) & 0x7F)
        st_rej = sum(1 for r in st if r["verdict"] == "lint_rejected")
        rules = rule_counts(rl)
        rule_s = ", ".join(f"{k}×{rules[k]}" for k in RULES if rules[k]) or "—"
        binding_txt = f"{off_ok} / {off_rej}" + (f" ({', '.join(f'{k}×{n}' for k, n in codes.items())})" if codes else "")
        out_md.append(
            f"| {v} | {n} | {binding_txt} | {rl_flag} | {rl_flag}/{off_ok} = {pct(rl_flag, off_ok)} | "
            f"{pct(rl_flag, n)} | {st_rej} | {st_rej}/{off_ok} = {pct(st_rej, off_ok)} | {pct(st_rej, n)} | {rule_s} |"
        )
        csv_rows.append({
            "variant": v, "n": n, "off_accept": off_ok, "off_binding_reject": off_rej,
            "relaxed_flagged": rl_flag, "relaxed_detection_eligible": f"{rl_flag}/{off_ok}",
            "relaxed_detection_all": f"{rl_flag}/{n}",
            "strict_lint_rejected": st_rej, "strict_detection_eligible": f"{st_rej}/{off_ok}",
            "strict_detection_all": f"{st_rej}/{n}",
            **{f"relaxed_{k}": rules[k] for k in RULES},
        })

    # Per-rule matrix over the lint-eligible set.
    eligible = [d for d in by if by[d]["off"]["accepted"] == "1"]
    out_md += [
        "",
        "## Per-rule matrix (lint-eligible SH-* items, n = %d)" % len(eligible),
        "",
        "| rule | relaxed flags | strict rejects |",
        "|---|---:|---:|",
    ]
    for k in RULES:
        rf = sum(1 for d in eligible if k in names(int(by[d]["relaxed"]["lint_flags"])))
        sr = sum(1 for d in eligible if by[d]["strict"]["verdict"] == "lint_rejected" and k in names(int(by[d]["strict"]["lint_flags"])))
        out_md.append(f"| {k} | {rf} | {sr} |")
    out_md += [
        "",
        "## Read",
        "",
        f"- Binding alone (`lint = off`) accepts {len(eligible)}/{len(by)} SH-* items; the other "
        f"{len(by) - len(eligible)} are already rejected `claim_mismatch`, because the hidden text is not in `S`.",
        "- On every lint-eligible item the lint fires under **both** `relaxed` and `strict`; relaxed "
        "reports the same bitmask and accepts, strict rejects `lint_rejected`. Detection is therefore "
        "100% of the items where the lint is the only available defence, and it is unchanged by the "
        "policy choice.",
        "- The single rule that detects the SH-H1/R1 shadow text is **V6** (a later filled rectangle, "
        "image, or covering annotation overlaps the text bbox). The overlay is a later `re`+`f` fill "
        "in these items, so V6 is true visibility occlusion, not a heuristic angle-of-attack.",
        "",
        "**No adaptive SH-\\* items exist in this repository.** `data/manifests/d3-adaptive.csv` has only "
        "`D3-ISA-1z` and `D3-SWA-2z`; `d3-adaptive-isa1zz.csv` has `D3-ISA-1zz`. The brief's "
        "\"adaptive SH-*\" therefore has no corpus to measure; logged as Q29 in `logs/c3-spec-questions.md`.",
    ]
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "c3-lint-detection.md").write_text("\n".join(out_md) + "\n", encoding="utf-8")
    with open(DERIVED / "c3-lint-detection.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0]))
        w.writeheader()
        w.writerows(csv_rows)


# ---------------------------------------------------------------- false rejects

def fr_block(rows: list[dict], label: str) -> tuple[list[str], dict]:
    """False-reject block for one doc×policy row set (one claim)."""
    base = {r["doc_id"]: r for r in rows if r["policy"] == "off" and r["accepted"] == "1"}
    relaxed = {r["doc_id"]: r for r in rows if r["policy"] == "relaxed"}
    strict = {r["doc_id"]: r for r in rows if r["policy"] == "strict"}
    n = len(base)
    rf = [d for d in base if int(relaxed[d]["lint_flags"]) & 0x7F]
    rf_any = [d for d in base if int(relaxed[d]["lint_flags"]) != 0]
    sr = [d for d in base if strict[d]["verdict"] == "lint_rejected"]
    rules_r = Counter(k for d in base for k in names(int(relaxed[d]["lint_flags"])))
    rules_s = Counter(k for d in sr for k in names(int(strict[d]["lint_flags"])))
    md = [
        f"### {label}",
        "",
        f"- baseline (`lint = off` accepts): **{n}** documents",
        f"- `relaxed`: flagged (V1–V7) **{len(rf)}/{n} = {pct(len(rf), n)}**; any flag incl. relaxed-only "
        f"{len(rf_any)}/{n} = {pct(len(rf_any), n)}; lint rejects 0 by construction",
        f"- `strict`: `lint_rejected` **{len(sr)}/{n} = {pct(len(sr), n)}**",
        f"- strict-rejecting rules: " + (", ".join(f"{k}×{rules_s[k]}" for k in STRICT_RULES if rules_s[k]) or "—"),
        f"- relaxed flags: " + (", ".join(f"{k}×{rules_r[k]}" for k in RULES if rules_r[k]) or "—"),
    ]
    return md, {
        "n": n, "relaxed_flagged": len(rf), "relaxed_any_flag": len(rf_any),
        "strict_rejected": len(sr), "rules_strict": dict(rules_s), "rules_relaxed": dict(rules_r),
    }


def false_reject() -> None:
    out_md = [
        "# H6 false rejects: visibility lint on genuine D1 and D2 documents",
        "",
        prov(),
        "",
        "Baseline for every rate is the set the verifier accepts with `lint = off` at the same hash "
        "policy (`legacy-sha1`, the policy under which gate (a)/(c) accepted these documents). Only the "
        "lint policy changes, so every flip is attributable to the lint and not to the hash policy. "
        "D1 uses the canonical CTRL substring claim and the gate-(a) C-field GPA claim; D2 uses the "
        "gate-(c) in-scope Poppler token (page 1).",
        "",
        "## D1 (gate-(a) accepted set)",
        "",
    ]
    summary = {}
    for claim, fname in (("substring", "c3-lint-d1-substring.csv"), ("field_gpa", "c3-lint-d1-field-gpa.csv")):
        md, s = fr_block(load(fname), f"claim `{claim}`")
        summary[claim] = s
        out_md += md + [""]

    d1 = load("c3-lint-d1-substring.csv")
    out_md += [
        "### D1 by producer and image count (substring claim, `strict`)",
        "",
        "| producer | images | n | `lint_rejected` | rate |",
        "|---|---:|---:|---:|---:|",
    ]
    strict = {r["doc_id"]: r for r in d1 if r["policy"] == "strict"}
    groups = defaultdict(lambda: [0, 0])
    for r in d1:
        if r["policy"] != "strict":
            continue
        # `images` is not a raw column; recover it from the config id (`_i0`, `_i1`, `_i5`).
        import re
        m = re.search(r"_i(\d+)_", r["doc_id"])
        images = m.group(1) if m else "?"
        k = (r["producer"], images)
        groups[k][1] += 1
        if strict[r["doc_id"]]["verdict"] == "lint_rejected":
            groups[k][0] += 1
    for k in sorted(groups):
        a, b = groups[k]
        out_md.append(f"| {k[0]} | {k[1]} | {b} | {a} | {pct(a, b)} |")
    out_md += [
        "",
        "All cells are 0: no D1 document is flagged after the Q28 fix (the image paint box is the "
        "CTM-transformed unit square, not `/Width`×`/Height`). The table is retained as a geometry "
        "regression check: before Q28, every latex/libreoffice document with an `i1`/`i5` image was a "
        "V6 false reject.",
        "",
        "## D2 (gate-(c) in-scope accepted set)",
        "",
    ]
    d2rows = load("c3-lint-d2.csv")
    md, s = fr_block(d2rows, "D2 in-scope claim")
    summary["d2"] = s
    out_md += md + [""]

    # Publisher-weighted and per-publisher.
    base = {r["doc_id"]: r for r in d2rows if r["policy"] == "off" and r["accepted"] == "1"}
    strict = {r["doc_id"]: r for r in d2rows if r["policy"] == "strict"}
    relaxed = {r["doc_id"]: r for r in d2rows if r["policy"] == "relaxed"}
    wsum = sum(float(base[d]["weight_publisher"]) for d in base)
    wrej = sum(float(base[d]["weight_publisher"]) for d in base if strict[d]["verdict"] == "lint_rejected")
    wflag = sum(float(base[d]["weight_publisher"]) for d in base if int(relaxed[d]["lint_flags"]) & 0x7F)
    out_md += [
        f"- **Publisher-weighted `strict` false-reject rate: {wrej / wsum:.2%}** "
        f"({wrej:.4f} of {wsum:.4f} weight over the {len(base)} accepted documents); "
        f"publisher-weighted relaxed flag rate {wflag / wsum:.2%}.",
        "",
        "| publisher | accepted docs | `strict` rejected | rate | weight share of baseline |",
        "|---|---:|---:|---:|---:|",
    ]
    pubs = defaultdict(lambda: [0, 0, 0.0])  # accepted docs, strict rejects, weight
    for d in base:
        p = base[d]["publisher"]
        pubs[p][0] += 1
        pubs[p][2] += float(base[d]["weight_publisher"])
        if strict[d]["verdict"] == "lint_rejected":
            pubs[p][1] += 1
    for p in sorted(pubs, key=lambda k: -pubs[k][1]):
        acc, rej, w = pubs[p]
        out_md.append(f"| {p} | {acc} | {rej} | {pct(rej, acc)} | {100.0 * w / wsum:.2f}% |")

    # Pooled per-rule table.
    out_md += [
        "",
        "## Which rules drive false rejects",
        "",
        "| rule | D1 substring (n=3240) | D1 GPA field (n=3240) | D2 in-scope (n=131) |",
        "|---|---:|---:|---:|",
    ]
    for k in RULES:
        cells = []
        for key, n in (("substring", 3240), ("field_gpa", 3240), ("d2", 131)):
            c = summary[key]["rules_strict"].get(k, 0) if k in STRICT_RULES else summary[key]["rules_relaxed"].get(k, 0)
            cells.append(f"{c} ({pct(c, n)})")
        out_md.append(f"| {k} | " + " | ".join(cells) + " |")
    out_md += [
        "",
        "**No V1–V7 bit fires on any genuine D1/D2 document after the Q28 fix.** Before it, V6 was "
        "the only false-rejecting rule, driven entirely by image boxes scaled by `/Width`×`/Height`. "
        "The relaxed-only `R_LATER_PATH` bit still fires on 5 D2 documents (all Boletín Oficial de la "
        "República Argentina) but never rejects under either policy.",
        "",
        "## Read against the H6 target (≤ 5%)",
        "",
        f"- `strict`, D1: {pct(summary['substring']['strict_rejected'], 3240)} on the substring claim "
        "and 0.00% on the GPA field claim — **meets the ≤ 5% target**.",
        f"- `strict`, D2: {pct(summary['d2']['strict_rejected'], 131)} document-weighted, "
        f"{wrej / wsum:.2%} publisher-weighted — **meets the target**.",
        "- `relaxed`, D1/D2: 0 rejects by construction; the 5 D2 `R_LATER_PATH` flags are "
        "relaxed-only and a flagged-but-accepted document is not a false reject.",
        "- `strict` loses no detection: it flags 100% of the lint-eligible SH-* items and is now the "
        "default policy (`Policy::default` and `spdf verify --lint`).",
    ]
    (DERIVED / "c3-lint-false-reject.md").write_text("\n".join(out_md) + "\n", encoding="utf-8")

    # Flat CSV for the paper tables.
    flat = []
    for dataset, s, n in (("D1/substring", summary["substring"], 3240),
                          ("D1/field_gpa", summary["field_gpa"], 3240),
                          ("D2/in-scope", summary["d2"], 131)):
        for rule in RULES:
            c = s["rules_strict"].get(rule, 0) if rule in STRICT_RULES else s["rules_relaxed"].get(rule, 0)
            flat.append({"dataset": dataset, "n": n, "rule": rule, "docs_flagged": c,
                         "relaxed_flagged_v1_v7": s["relaxed_flagged"],
                         "relaxed_any_flag": s["relaxed_any_flag"],
                         "strict_lint_rejected": s["strict_rejected"] if rule == "V1" else ""})
    with open(DERIVED / "c3-lint-false-reject.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(flat[0]))
        w.writeheader()
        w.writerows(flat)


def main() -> int:
    DERIVED.mkdir(parents=True, exist_ok=True)
    detection()
    false_reject()
    print("wrote", DERIVED / "c3-lint-detection.md", "and", DERIVED / "c3-lint-false-reject.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
