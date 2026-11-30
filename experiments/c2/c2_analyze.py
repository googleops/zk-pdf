#!/usr/bin/env python3
"""C2 analysis: cycle breakdown, cost model, H1' crossover, usability.

Inputs (all produced by c2_run.py / native_claims.py / sample.py):
  results/raw/c2/c2-runs.csv          long-format profiled execute-only rows (stock, opt)
  data/manifests/c2-claims.csv        claims + reject classes for every candidate document
  data/manifests/c2-d1-sample.csv     stratified D1 sample (300)
  data/manifests/c2-d2-docs.csv       unique D2 documents (171)
  data/manifests/d2.csv               D2 feature rows (deduplicated by sha256 in c2-d2-docs)

Outputs (results/derived/c2-*):
  c2-breakdown.csv           per document x build: category cycles/shares + features
  c2-determinism.csv         rep1 vs rep2 cycle equality on the selected documents
  c2-usability.csv/.md       D1/D2 reject classes and E7e usability
  c2-model-coefficients.csv  OLS and Huber coefficients with 95% CI (full-D1 fit)
  c2-model-metrics.csv       train/test/CV/D2 metrics for total and per-category models
  c2-model-predictions.csv   D1 test + D2 predictions (for the plot and external check)
  c2-model.md                model summary
  c2-h1p-bins.csv            hash+parse share by size bin, bootstrap CI
  c2-h1p.md                  crossover estimates and H1' threshold test
  c2-pred-vs-actual.png      total cycles predicted vs actual, stock/opt
  c2-h1p-crossover.png       share vs file size with fitted curve and bootstrap band
  c2-breakdown.png           stacked category shares per build (D1 sample + D2)

Usage:
  ~/miniconda3/envs/myenv/bin/python experiments/c2/c2_analyze.py
"""
from __future__ import annotations

import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402
from scipy.optimize import least_squares  # noqa: E402
from sklearn.model_selection import KFold, train_test_split  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RAW = REPO / "results" / "raw" / "c2"
DER = REPO / "results" / "derived"
RUNS = RAW / "c2-runs.csv"
CLAIMS = REPO / "data" / "manifests" / "c2-claims.csv"
D1_SAMPLE = REPO / "data" / "manifests" / "c2-d1-sample.csv"
D2_DOCS = REPO / "data" / "manifests" / "c2-d2-docs.csv"
SEED = 20261128
BSTRAP = 2000
H1_BSTRAP = 1000
HBSTRAP = 500

CATEGORIES = ["hash", "inflate", "parse", "text", "rsa", "commit", "io", "other"]
COLORS = {"hash": "#d62728", "inflate": "#ff7f0e", "parse": "#bcbd22", "text": "#2ca02c",
          "rsa": "#1f77b4", "commit": "#8c564b", "io": "#7f7f7f", "other": "#c7c7c7"}
BUILD_LABEL = {"stock": "stock zkPDF", "opt": "zkPDF-opt"}


def category_cycles(metrics: dict, regions: dict) -> dict:
    R = lambda n: regions.get(n, 0)  # noqa: E731
    cat = {
        "hash": R("hash-signed-bytes"),
        "rsa": R("rsa-pubkey") + R("rsa-verify") + R("sig-pubkey-encode") + R("ecdsa-verify"),
        "inflate": R("inflate-objstm") + R("inflate-content") + R("inflate-form") + R("inflate-font"),
        "text": (R("text-fonts-page") + R("text-fonts-form") - R("inflate-font")
                 + R("text-tokenize") + R("text-tokenize-form")
                 + R("text-decode") - R("text-tokenize-form") - R("text-fonts-form")
                 - R("inflate-form")),
        "parse": (R("sig-byterange-scan") + R("sig-cms-parse")
                  + R("pdf-parse-objects") - R("inflate-objstm")
                  + R("pdf-page-tree") - R("inflate-content") - R("text-fonts-page")),
        "commit": R("commit"),
        "io": R("io-read"),
    }
    total = int(metrics["cycles"])
    cat["other"] = total - sum(cat.values())
    cat["total"] = total
    return cat


def load_runs() -> dict:
    runs: dict[tuple, dict] = {}
    if not RUNS.exists():
        sys.exit(f"missing {RUNS}; run c2_run.py first")
    files = [RUNS] + ([RAW / "c2-determinism-runs.csv"] if (RAW / "c2-determinism-runs.csv").exists() else [])
    for row in (row for path in files for row in csv.DictReader(open(path, newline=""))):
        cfg = json.loads(row["config"])
        key = (cfg["doc_id"], cfg["build"], int(row["repetition"]))
        rec = runs.setdefault(key, {"cfg": cfg, "metrics": {}, "regions": {}, "valid": row.get("valid_claim")})
        m = row["metric"]
        if m.startswith("region:"):
            rec["regions"][m[7:]] = int(float(row["value"]))
        elif m.startswith("invocations:"):
            pass
        else:
            rec["metrics"][m] = float(row["value"])
    return runs


def feature_tables() -> tuple[dict, dict]:
    d1 = {}
    for r in csv.DictReader(open(D1_SAMPLE, newline="")):
        key = r["key"]
        bits = int(key.split("-")[0].replace("rsa", ""))
        d1[r["config_id"]] = {
            "corpus": "D1", "doc_id": r["config_id"],
            "file_bytes": int(r["file_bytes"]), "signed_bytes": int(r["signed_byterange_bytes"]),
            "pages": int(r["pages"]), "num_objects": int(r["num_objects"]),
            "num_streams": int(r["num_streams"]), "num_revisions": int(r["num_revisions"]),
            "content_stream_compressed_bytes": int(r["content_stream_compressed_bytes"]),
            "content_stream_inflated_bytes": int(r["content_stream_inflated_bytes"]),
            "producer": r["producer"], "key_bits": bits, "hash_alg": key.split("-")[1],
            "fonts": r["fonts"], "images": int(r["images"]), "compression": r["compression"],
            "updates": int(r["updates"]), "weight": 1.0,
        }
    d2 = {}
    for r in csv.DictReader(open(D2_DOCS, newline="")):
        d2[r["doc_id"]] = {
            "corpus": "D2", "doc_id": r["doc_id"], "file_bytes": int(r["bytes"]),
            "signed_bytes": int(r["signed_bytes"]), "pages": int(r["pages"]),
            "num_objects": int(r["num_objects"]), "num_streams": int(r["num_streams"]),
            "num_revisions": int(r["num_revisions"]),
            "content_stream_compressed_bytes": int(r["content_stream_compressed_bytes"]),
            "content_stream_inflated_bytes": int(r["content_stream_inflated_bytes"]),
            "producer": r["producer"], "key_bits": int(r["key_bits"]),
            "hash_alg": r["hash_alg"], "publisher": r["publisher"],
            "country": r["country"], "sig_subfilter": r["sig_subfilter"],
            "post_signature_content": r["post_signature_content"],
            "byterange_covers_file": r["byterange_covers_file"],
            "weight": float(r["d2_weight_publisher"]),
        }
    for f in (d1, d2):
        for v in f.values():
            v["sha_blocks"] = math.ceil(v["signed_bytes"] / (128 if v["hash_alg"] == "sha512" else 64))
            v["signed_mib"] = v["signed_bytes"] / 1048576
    return d1, d2


def public_values(runs: dict) -> pd.DataFrame:
    """Public values printed by the host (they are guest outputs, not host-side numbers)."""
    out = []
    for (doc, build, rep), rec in sorted(runs.items()):
        if rec["valid"] != "1":
            continue
        f = RAW / "logs" / f"{doc}__{build}__rep{rep}.stdout.txt"
        if not f.exists():
            continue
        text = f.read_text(errors="replace")
        row = {"doc_id": doc, "build": build, "repetition": rep}
        for key, pattern in (("digest", r"Message digest hash: 0x([0-9a-f]+)"),
                             ("signer", r"Signer key hash: 0x([0-9a-f]+)"),
                             ("substring", r"Substring hash: 0x([0-9a-f]+)"),
                             ("nullifier", r"Nullifier: 0x([0-9a-f]+)")):
            m = re.search(pattern, text)
            row[key] = m.group(1) if m else ""
        out.append(row)
    return pd.DataFrame(out)


def check_public_values(pv: pd.DataFrame) -> None:
    if not len(pv):
        return
    pv.to_csv(DER / "c2-public-values.csv", index=False)
    mism = []
    for doc, g in pv.groupby("doc_id"):
        builds = set(g.build)
        if len(builds) < 2:
            continue
        for key in ("digest", "signer", "substring", "nullifier"):
            if g[key].nunique(dropna=False) != 1:
                mism.append((doc, key))
    print(f"public values: {len(pv)} runs; stock/opt mismatches: {len(mism)}")
    if mism:
        print("  e.g.", mism[:5])

def breakdown(runs: dict, feats: dict) -> pd.DataFrame:
    rows = []
    for (doc, build, rep), rec in sorted(runs.items()):
        if not (rec["valid"] == "1" and rec["metrics"].get("exit_code") == 0
                and rec["metrics"].get("substring_matches") == 1
                and rec["metrics"].get("guest_ok") == 1):
            continue
        cat = category_cycles(rec["metrics"], rec["regions"])
        f = feats.get(doc)
        if not f:
            continue
        neg = min(cat[c] for c in CATEGORIES)
        other_pct = 100 * cat["other"] / cat["total"]
        rows.append({**f, "build": build, "repetition": rep,
                     **{f"cycles_{c}": cat[c] for c in CATEGORIES}, "cycles_total": cat["total"],
                     **{f"pct_{c}": 100 * cat[c] / cat["total"] for c in CATEGORIES},
                     "hash_parse_pct": 100 * (cat["hash"] + cat["parse"]) / cat["total"],
                     "h1_full_pct": 100 * (cat["hash"] + cat["parse"] + cat["inflate"] + cat["text"]) / cat["total"],
                     "guardrail_ok": int(neg >= 0 and other_pct < 5.0)})
    df = pd.DataFrame(rows)
    keys = ["corpus", "doc_id", "build"]
    numeric = [c for c in df.columns if c.startswith(("cycles_", "pct_"))
               or c in ("hash_parse_pct", "h1_full_pct", "guardrail_ok", "weight")]
    # one row per (doc, build): median over repetitions (cycles are deterministic; checked separately)
    agg = df.groupby(keys)[numeric].median().reset_index()
    meta_cols = [c for c in df.columns if c not in numeric + ["repetition"]]
    agg = agg.merge(df.drop_duplicates(keys)[meta_cols], on=keys, how="left")
    return agg


def determinism(runs: dict) -> pd.DataFrame:
    reps = defaultdict(dict)
    for (doc, build, rep), rec in runs.items():
        if (rec["valid"] == "1" and rec["metrics"].get("exit_code") == 0
                and rec["metrics"].get("substring_matches") == 1 and rec["metrics"].get("guest_ok") == 1):
            reps[(doc, build)][rep] = (int(rec["metrics"]["cycles"]), rec["regions"])
    out = []
    for (doc, build), rr in sorted(reps.items()):
        if len(rr) < 2:
            continue
        (c1, r1), (c2, r2) = rr[1], rr[2]
        keys = set(r1) | set(r2)
        diffs = {k: r2.get(k, 0) - r1.get(k, 0) for k in keys}
        out.append({"doc_id": doc, "build": build, "cycles_rep1": c1, "cycles_rep2": c2,
                    "cycles_equal": int(c1 == c2), "regions_equal": int(all(v == 0 for v in diffs.values())),
                    "max_region_abs_diff": max((abs(v) for v in diffs.values()), default=0)})
    cols = ["doc_id", "build", "cycles_rep1", "cycles_rep2", "cycles_equal", "regions_equal",
            "max_region_abs_diff"]
    return pd.DataFrame(out, columns=cols)


def usability(claims: list[dict], runs: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    meta2 = {r["doc_id"]: r for r in csv.DictReader(open(D2_DOCS, newline=""))}
    rows = []
    for r in claims:
        confirmed = any(k[0] == r["doc_id"] and rec["valid"] == "1" for k, rec in runs.items())
        failed_with = {rec["cfg"].get("reject_class", "") for k, rec in runs.items()
                       if k[0] == r["doc_id"]}
        extra = {}
        if r["corpus"] == "D2" and r["doc_id"] in meta2:
            extra = {"publisher": meta2[r["doc_id"]]["publisher"],
                     "country": meta2[r["doc_id"]]["country"]}
        rows.append({**r, **extra, "run_confirmed": int(confirmed),
                     "run_timeout": int("host_timeout" in failed_with)})
    df = pd.DataFrame(rows)
    df["reject_class"] = df["reject_class"].replace("", "supported")
    tab = (df.groupby(["corpus", "reject_class"]).size().reset_index(name="count")
           .sort_values(["corpus", "count"], ascending=[True, False]))
    # run-confirmed class: a pre-classified supported doc can still fail in the guest
    def final_class(r):
        if r["reject_class"] != "supported":
            return r["reject_class"]
        if r["run_confirmed"] == 1:
            return "supported"
        if r.get("run_timeout") == 1:
            return "host_timeout"
        return "guest_or_host_failure"
    df["final_class"] = df.apply(final_class, axis=1)
    tab = (df.groupby(["corpus", "final_class"]).size().reset_index(name="count")
           .sort_values(["corpus", "count"], ascending=[True, False]))
    tab["usability_pct"] = tab.apply(
        lambda r: 100 * r["count"] / len(df[df.corpus == r["corpus"]]), axis=1)
    return tab, df


def write_usability(df: pd.DataFrame, tab: pd.DataFrame) -> None:
    df.to_csv(DER / "c2-usability.csv", index=False)
    lines = ["# C2 usability (E7e): documents zkPDF can process\n",
             "Reject classes come from zkPDF's own native extractor/verifier before profiling; "
             "`guest_or_host_failure` is a pre-classified document whose guest run did not produce a valid claim. "
             "D2 counts are unique sha256 documents (171); the collection manifest has 198 rows.\n"]
    for corpus in ("D1", "D2"):
        sub = tab[tab.corpus == corpus]
        n = int(sub["count"].sum())
        ok = int(sub.loc[sub.final_class == "supported", "count"].sum())
        native_ok = int((df[df.corpus == corpus].reject_class == "supported").sum())
        lines.append(f"## {corpus}: {ok}/{n} run-confirmed supported ({100 * ok / n:.1f}%); "
                     f"{native_ok}/{n} native-supported\n")
        lines.append("| final class | documents | share |")
        lines.append("|---|---:|---:|")
        for _, r in sub.iterrows():
            lines.append(f"| {r['final_class']} | {r['count']} | {100 * r['count'] / n:.1f}% |")
        reject = df[(df.corpus == corpus) & (df.reject_class != "supported")]
        if len(reject):
            lines.append("\n| reject class | docs | example detail |")
            lines.append("|---|---:|---|")
            for cls, g in reject.groupby("reject_class"):
                detail = str(g.iloc[0]["reject_detail"]).replace("|", "\\|")[:150]
                lines.append(f"| {cls} | {len(g)} | `{detail}` |")
        to = df[(df.corpus == corpus) & (df.final_class == "host_timeout")]
        if len(to):
            lines.append("\n| host_timeout doc | bytes | publisher |")
            lines.append("|---|---:|---|")
            for _, r in to.iterrows():
                lines.append(f"| {r['doc_id']} | {int(r['bytes'])} | {r.get('publisher', '')} |")
        lines.append("")
    d2 = df[df.corpus == "D2"]
    lines.append("## D2 by publisher\n")
    lines.append("| publisher | docs | supported | usability |")
    lines.append("|---|---:|---:|---:|")
    for pub, g in d2.groupby("publisher"):
        ok = int((g.final_class == "supported").sum())
        lines.append(f"| {pub} | {len(g)} | {ok} | {100 * ok / len(g):.1f}% |")
    lines.append("")
    (DER / "c2-usability.md").write_text("\n".join(lines))

# ---------------------------- cost model ----------------------------

CONT = ["file_bytes", "signed_bytes", "sha_blocks", "num_objects", "num_streams", "pages",
        "content_stream_compressed_bytes", "content_stream_inflated_bytes", "num_revisions"]
# sha_blocks is an exact affine transform of signed_bytes when every doc uses the same block size
# (D1: SHA-1 and SHA-256 are both 64-byte-block). The total-cycles models therefore use signed_bytes
# and leave the per-block rate to the `hash` category model; otherwise the two columns are collinear.
# file_bytes - signed_bytes is exactly 8,194 in the D1 grid (the first signature's /Contents
# block), so the two are perfectly collinear; the total model uses signed_bytes and the io
# category model uses file_bytes. sha_blocks is likewise an exact transform of signed_bytes.
TOTAL_CONT = [c for c in CONT if c not in ("sha_blocks", "file_bytes")]
CAT_KEYS = ["hash_alg", "key_bits", "producer"]


def design(df: pd.DataFrame, cont: list[str], cats: dict[str, list[str]],
           interactions: list[tuple[str, str]] | None = None,
           drop_zero: bool = True) -> pd.DataFrame:
    X = pd.DataFrame(index=df.index)
    X["intercept"] = 1.0
    for c in cont:
        X[c] = df[c].astype(float)
    for col, levels in cats.items():
        for lev in levels:
            X[f"{col}={lev}"] = (df[col].astype(str) == str(lev)).astype(float)
    if interactions:
        for base, cat in interactions:
            for lev in cats[cat]:
                X[f"{base}:{cat}={lev}"] = X[base] * X[f"{cat}={lev}"]
    if drop_zero:
        X = X.loc[:, X.std(ddof=0) > 0]
    return X


def ols(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(X, y, rcond=None)[0]


def ols_with_ci(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    beta = ols(X, y)
    resid = y - X @ beta
    n, p = X.shape
    dof = max(n - p, 1)
    sigma2 = resid @ resid / dof
    xtx_inv = np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.maximum(np.diag(xtx_inv) * sigma2, 0))
    tcrit = stats.t.ppf(0.975, dof)
    r2 = 1 - (resid @ resid) / max(((y - y.mean()) ** 2).sum(), 1e-12)
    return beta, beta - tcrit * se, beta + tcrit * se, r2


def huber_irls(X: np.ndarray, y: np.ndarray, c: float = 1.345, iters: int = 50) -> np.ndarray:
    beta = ols(X, y)
    for _ in range(iters):
        r = y - X @ beta
        s = 1.4826 * np.median(np.abs(r - np.median(r)))
        if s <= 0:
            break
        u = np.abs(r) / (c * s)
        w = np.where(u <= 1, 1.0, 1.0 / np.maximum(u, 1e-12))
        sw = np.sqrt(w)
        beta_new = ols(X * sw[:, None], y * sw)
        if np.max(np.abs(beta_new - beta)) < 1e-8 * (1 + np.max(np.abs(beta))):
            beta = beta_new
            break
        beta = beta_new
    return beta


def huber_ci(X: np.ndarray, y: np.ndarray, B: int = HBSTRAP, seed: int = SEED) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    beta = huber_irls(X, y)
    rng = np.random.default_rng(seed)
    draws = []
    n = len(y)
    for _ in range(B):
        idx = rng.integers(0, n, n)
        with np.errstate(all="ignore"):
            draws.append(huber_irls(X[idx], y[idx]))
    draws = np.array(draws)
    return beta, np.percentile(draws, 2.5, axis=0), np.percentile(draws, 97.5, axis=0)


def mape(actual: np.ndarray, pred: np.ndarray) -> float:
    return float(np.mean(np.abs(pred - actual) / np.maximum(actual, 1e-9)) * 100)


def mdape(actual: np.ndarray, pred: np.ndarray) -> float:
    return float(np.median(np.abs(pred - actual) / np.maximum(actual, 1e-9)) * 100)


def smape(actual: np.ndarray, pred: np.ndarray) -> float:
    return float(np.mean(2 * np.abs(pred - actual) / np.maximum(np.abs(pred) + np.abs(actual), 1e-9)) * 100)


def r2(actual: np.ndarray, pred: np.ndarray) -> float:
    ss_res = ((actual - pred) ** 2).sum()
    ss_tot = ((actual - actual.mean()) ** 2).sum()
    return float(1 - ss_res / max(ss_tot, 1e-12))


def fit_predict(design_df: pd.DataFrame, y: np.ndarray, method: str) -> np.ndarray:
    X = design_df.to_numpy(float)
    return X @ (ols(X, y) if method == "ols" else huber_irls(X, y))


def model_specs() -> dict[str, dict]:
    return {
        "total": {"cont": TOTAL_CONT, "cats": {"hash_alg": ["sha256", "sha512"],
                                                "key_bits": ["3072", "4096"],
                                                "producer": ["latex", "libreoffice"]}},
        "total_portable": {"cont": TOTAL_CONT, "cats": {"hash_alg": ["sha256"],
                                                         "key_bits": ["3072", "4096"]}},
        "hash": {"cont": ["sha_blocks"], "cats": {"hash_alg": ["sha256"]},
                 "interaction": True},
        "parse": {"cont": ["signed_bytes", "num_objects", "num_streams", "pages"], "cats": {}},
        "rsa": {"cont": [], "cats": {"key_bits": ["3072", "4096"]}},
        "inflate": {"cont": ["content_stream_inflated_bytes", "content_stream_compressed_bytes",
                             "num_streams", "num_objects", "pages"], "cats": {}},
        "text": {"cont": ["pages", "content_stream_inflated_bytes", "num_streams", "num_objects"],
                 "cats": {}},
        "commit": {"cont": [], "cats": {}},
        "io": {"cont": ["file_bytes"], "cats": {}},
        # residual glue/allocator/tracker cycles; reported for completeness, not part of the
        # mechanism sum (hash+parse+rsa+inflate+text+commit+io)
        "other": {"cont": TOTAL_CONT, "cats": {}},
    }


def build_design(df: pd.DataFrame, spec: dict, ref_cols: list[str] | None = None) -> pd.DataFrame:
    cats = {k: v for k, v in spec["cats"].items()}
    if spec.get("interaction"):
        # hash: separate cycles-per-block slope for each hash algorithm observed in training
        X = pd.DataFrame(index=df.index)
        levels = sorted(df["hash_alg"].astype(str).unique())
        for lev in levels:
            X[f"sha_blocks:{lev}"] = df["sha_blocks"].astype(float) * (df["hash_alg"].astype(str) == lev)
        return X
    X = design(df, spec["cont"], cats, drop_zero=False)
    if ref_cols is not None:
        for c in ref_cols:
            if c not in X:
                X[c] = 0.0
    # drop columns that are constant zero in this training frame, but remember them via ref_cols
    keep = ["intercept"] + [c for c in X.columns if c != "intercept" and X[c].std(ddof=0) > 0]
    return X[keep]


def align_design(Xtr: pd.DataFrame, df: pd.DataFrame, spec: dict) -> pd.DataFrame:
    X = build_design(df, spec)
    for c in Xtr.columns:
        if c not in X:
            X[c] = 0.0
    return X[Xtr.columns]


def category_target(df: pd.DataFrame, cat: str) -> np.ndarray:
    return df[f"cycles_{cat}"].to_numpy(float)


def max_vif(X: pd.DataFrame) -> tuple[str, float]:
    best = ("", 0.0)
    cols = [c for c in X.columns if c != "intercept"]
    for c in cols:
        others = [o for o in cols if o != c]
        if not others:
            continue
        yv = X[c].to_numpy(float)
        Xo = np.column_stack([np.ones(len(X))] + [X[o].to_numpy(float) for o in others])
        pred = Xo @ ols(Xo, yv)
        r2v = 1 - ((yv - pred) ** 2).sum() / max(((yv - yv.mean()) ** 2).sum(), 1e-12)
        vif = 1 / max(1 - r2v, 1e-12)
        if vif > best[1]:
            best = (c, vif)
    return best

def coef_unit(model: str, feature: str) -> str:
    if feature.startswith("sha_blocks"):
        return "cycles per 64-byte SHA block"
    if feature in ("signed_bytes", "file_bytes", "content_stream_inflated_bytes",
                   "content_stream_compressed_bytes"):
        return "cycles per byte"
    if feature in ("num_objects", "num_streams", "pages"):
        return f"cycles per {feature.replace('num_', '').rstrip('s')}"
    if feature == "num_revisions":
        return "cycles per revision"
    if feature.startswith("key_bits=") or (model == "rsa" and feature == "intercept"):
        return "cycles per signature"
    if feature.startswith(("hash_alg=", "producer=")):
        return "cycles (level shift)"
    if feature == "intercept":
        return "cycles"
    return "cycles per unit"


def run_models(bd: pd.DataFrame, d2: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    d1 = bd[bd.corpus == "D1"].copy()
    d2v = bd[bd.corpus == "D2"].copy()
    specs = model_specs()
    coef_rows, metric_rows, pred_rows = [], [], []

    for build in ("stock", "opt"):
        b1 = d1[d1.build == build].reset_index(drop=True)
        b2 = d2v[d2v.build == build].reset_index(drop=True)
        train_idx, test_idx = train_test_split(np.arange(len(b1)), test_size=0.2,
                                               random_state=SEED, shuffle=True)
        kf = KFold(5, shuffle=True, random_state=SEED)
        folds = list(kf.split(b1))
        for name, spec in specs.items():
            Xtr_all = build_design(b1, spec)
            ytr_all = category_target(b1, "total") if name == "total" else (
                category_target(b1, "total") if name == "total_portable" else category_target(b1, name))
            Xa = Xtr_all.to_numpy(float)
            for method in ("ols", "huber"):
                beta = ols(Xa, ytr_all) if method == "ols" else huber_irls(Xa, ytr_all)
                if method == "ols":
                    _, lo, hi, r2_fit = ols_with_ci(Xa, ytr_all)
                else:
                    _, lo, hi = huber_ci(Xa, ytr_all)
                    r2_fit = r2(ytr_all, Xa @ beta)
                for col, b, l, h in zip(Xtr_all.columns, beta, lo, hi):
                    coef_rows.append({"build": build, "model": name, "method": method,
                                      "feature": col, "coef": b, "ci_low": l, "ci_high": h,
                                      "unit": coef_unit(name, col)})
                # 80/20 held-out
                Xt = Xtr_all.iloc[train_idx].to_numpy(float)
                Xe = Xtr_all.iloc[test_idx].to_numpy(float)
                yt, ye = ytr_all[train_idx], ytr_all[test_idx]
                bt = ols(Xt, yt) if method == "ols" else huber_irls(Xt, yt)
                pe = Xe @ bt
                # 5-fold CV
                cv_pred = np.empty(len(b1))
                for tr, te in folds:
                    bf = ols(Xtr_all.iloc[tr].to_numpy(float), ytr_all[tr]) if method == "ols" \
                        else huber_irls(Xtr_all.iloc[tr].to_numpy(float), ytr_all[tr])
                    cv_pred[te] = Xtr_all.iloc[te].to_numpy(float) @ bf
                # external D2 (full D1 fit); producer dummies unseen -> reference level
                X2 = align_design(Xtr_all, b2, spec) if len(b2) else None
                if X2 is not None:
                    p2 = X2.to_numpy(float) @ beta
                    act2 = category_target(b2, "total") if name.startswith("total") else category_target(b2, name)
                    w = b2["weight"].to_numpy(float)
                    d2_mape = mape(act2, p2)
                    d2_mape_w = float(np.average(np.abs(p2 - act2) / np.maximum(act2, 1e-9), weights=w) * 100)
                    d2_r2 = r2(act2, p2)
                    d2_md = mdape(act2, p2)
                    d2_sm = smape(act2, p2)
                    keep512 = (b2["hash_alg"].astype(str) != "sha512").to_numpy()
                    d2_mape_x = mape(act2[keep512], p2[keep512]) if keep512.any() else float("nan")
                    for doc, a, p, wt, corpus in zip(b2["doc_id"], act2, p2, w, b2["corpus"]):
                        pred_rows.append({"build": build, "model": name, "method": method,
                                          "corpus": corpus, "doc_id": doc, "actual": a, "predicted": p,
                                          "split": "d2", "weight": wt})
                else:
                    d2_mape = d2_mape_w = d2_r2 = d2_mape_x = d2_md = d2_sm = float("nan")
                for doc, a, p in zip(b1["doc_id"].iloc[test_idx], ye, pe):
                    pred_rows.append({"build": build, "model": name, "method": method,
                                      "corpus": "D1", "doc_id": doc, "actual": a, "predicted": p,
                                      "split": "test", "weight": 1.0})
                vif_col, vif_val = max_vif(Xtr_all)
                metric_rows.append({
                    "build": build, "model": name, "method": method,
                    "max_vif_feature": vif_col, "max_vif": vif_val,
                    "n_train": len(train_idx), "n_test": len(test_idx),
                    "r2_train": r2_fit, "r2_test": r2(ye, pe), "mape_test": mape(ye, pe),
                    "mdape_test": mdape(ye, pe), "smape_test": smape(ye, pe),
                    "cv_mape_mean": float(np.mean([mape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                    "cv_mape_sd": float(np.std([mape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                    "cv_smape_mean": float(np.mean([smape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                    "cv_r2": r2(ytr_all, cv_pred),
                    "d2_mape": d2_mape, "d2_mape_publisher_weighted": d2_mape_w, "d2_r2": d2_r2,
                    "d2_mdape": d2_md, "d2_smape": d2_sm, "d2_mape_excl_sha512": d2_mape_x,
                })
        # additive model: sum of the per-category models, same split/CV/external protocol
        cats = [c for c in ("hash", "parse", "rsa", "inflate", "text", "commit", "io") if c in specs]
        for method in ("ols", "huber"):
            def fit_add(frame: pd.DataFrame) -> dict:
                out = {}
                for c in cats:
                    Xc = build_design(frame, specs[c])
                    Xa = Xc.to_numpy(float)
                    out[c] = (list(Xc.columns), ols(Xa, category_target(frame, c))
                              if method == "ols" else huber_irls(Xa, category_target(frame, c)))
                return out
            def pred_add(fitted: dict, frame: pd.DataFrame) -> np.ndarray:
                total = np.zeros(len(frame))
                for c, (cols, beta) in fitted.items():
                    Xf = build_design(frame, specs[c])
                    for col in cols:
                        if col not in Xf:
                            Xf[col] = 0.0
                    total += np.maximum(Xf[cols].to_numpy(float) @ beta, 0.0)
                return total
            fitted = fit_add(b1)
            ytr_all = category_target(b1, "total")
            # held-out: refit on train subset only
            fit_tr = fit_add(b1.iloc[train_idx].reset_index(drop=True))
            pe = pred_add(fit_tr, b1.iloc[test_idx].reset_index(drop=True))
            ye = ytr_all[test_idx]
            cv_pred = np.empty(len(b1))
            for tr, te in folds:
                f = fit_add(b1.iloc[tr].reset_index(drop=True))
                cv_pred[te] = pred_add(f, b1.iloc[te].reset_index(drop=True))
            p2 = pred_add(fitted, b2) if len(b2) else None
            act2 = category_target(b2, "total") if len(b2) else None
            if p2 is not None:
                w = b2["weight"].to_numpy(float)
                d2_mape = mape(act2, p2)
                d2_mape_w = float(np.average(np.abs(p2 - act2) / np.maximum(act2, 1e-9), weights=w) * 100)
                d2_r2 = r2(act2, p2)
                d2_md = mdape(act2, p2)
                d2_sm = smape(act2, p2)
                keep512 = (b2["hash_alg"].astype(str) != "sha512").to_numpy()
                d2_mape_x = mape(act2[keep512], p2[keep512]) if keep512.any() else float("nan")
                for doc, a, p, wt in zip(b2["doc_id"], act2, p2, w):
                    pred_rows.append({"build": build, "model": "additive", "method": method,
                                      "corpus": "D2", "doc_id": doc, "actual": a, "predicted": p,
                                      "split": "d2", "weight": wt})
            else:
                d2_mape = d2_mape_w = d2_r2 = d2_mape_x = d2_md = d2_sm = float("nan")
            for doc, a, p in zip(b1["doc_id"].iloc[test_idx], ye, pe):
                pred_rows.append({"build": build, "model": "additive", "method": method,
                                  "corpus": "D1", "doc_id": doc, "actual": a, "predicted": p,
                                  "split": "test", "weight": 1.0})
            metric_rows.append({
                "build": build, "model": "additive", "method": method,
                "max_vif_feature": "", "max_vif": float("nan"), "n_train": len(train_idx),
                "n_test": len(test_idx), "r2_train": r2(ytr_all, pred_add(fitted, b1)),
                "r2_test": r2(ye, pe), "mape_test": mape(ye, pe),
                "mdape_test": mdape(ye, pe), "smape_test": smape(ye, pe),
                "cv_mape_mean": float(np.mean([mape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                "cv_mape_sd": float(np.std([mape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                "cv_smape_mean": float(np.mean([smape(ytr_all[te], cv_pred[te]) for _, te in folds])),
                "cv_r2": r2(ytr_all, cv_pred), "d2_mape": d2_mape,
                "d2_mape_publisher_weighted": d2_mape_w, "d2_r2": d2_r2,
                "d2_mdape": d2_md, "d2_smape": d2_sm, "d2_mape_excl_sha512": d2_mape_x,
            })
            # coefficients of the additive components are already in coef_rows
    return pd.DataFrame(coef_rows), pd.DataFrame(metric_rows), pd.DataFrame(pred_rows)


def write_model_outputs(coef: pd.DataFrame, met: pd.DataFrame, pred: pd.DataFrame) -> None:
    coef.to_csv(DER / "c2-model-coefficients.csv", index=False)
    met.to_csv(DER / "c2-model-metrics.csv", index=False)
    pred.to_csv(DER / "c2-model-predictions.csv", index=False)

    lines = ["# C2 cost model: cycles from PDF features\n",
             "D1 sample = training distribution; D2 = external validation (never used in fitting). "
             "Cycles come from execute-only profiled runs (`results/raw/c2/c2-runs.csv`). "
             "OLS CIs are analytic; Huber (IRLS, c=1.345) CIs are percentile bootstrap "
             f"({HBSTRAP} resamples). Held-out = 20% of D1; CV = 5-fold on D1.\n"]
    for build in ("stock", "opt"):
        lines.append(f"## {BUILD_LABEL[build]}\n")
        lines.append("### Headline coefficients (cycles per unit)\n")
        lines.append("| model | method | feature | coefficient | 95% CI | unit |")
        lines.append("|---|---|---|---:|---|---|")
        want = [("hash", ["sha_blocks:sha1", "sha_blocks:sha256"]),
                ("parse", ["num_objects", "signed_bytes", "num_streams"]),
                ("rsa", ["intercept", "key_bits=3072", "key_bits=4096"]),
                ("inflate", ["content_stream_inflated_bytes"]),
                ("io", ["file_bytes"])]
        for model, feats in want:
            for f in feats:
                r = coef[(coef.build == build) & (coef.model == model) & (coef.feature == f)
                         & (coef.method == "ols")]
                if len(r):
                    r = r.iloc[0]
                    lines.append(f"| {model} | OLS | {f} | {r.coef:,.1f} | "
                                 f"[{r.ci_low:,.1f}, {r.ci_high:,.1f}] | {r.unit} |")
        lines.append("")
        lines.append("`rsa` intercept = RSA-2048 baseline; `key_bits=3072/4096` are increments over it.\n")
        lines.append("### total_portable coefficients (OLS, adjusted effects)\n")
        lines.append("| feature | coefficient | 95% CI | unit |")
        lines.append("|---|---:|---|---|")
        tt = coef[(coef.build == build) & (coef.model == "total_portable") & (coef.method == "ols")]
        for _, r in tt.iterrows():
            lines.append(f"| {r.feature} | {r.coef:,.1f} | [{r.ci_low:,.1f}, {r.ci_high:,.1f}] | {r.unit} |")
        lines.append("")
        lines.append("### Total-cycles model metrics\n")
        lines.append("| model | method | R² train | R² 20% test | MAPE test % | MdAPE test % | CV MAPE % | CV R² | D2 MAPE % | D2 MAPE w % | D2 MdAPE % | D2 MAPE (no SHA-512) % | D2 R² |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for _, r in met[met.build == build].iterrows():
            lines.append(f"| {r.model} | {r.method} | {r.r2_train:.3f} | {r.r2_test:.3f} | "
                         f"{r.mape_test:.1f} | {r.mdape_test:.1f} | "
                         f"{r.cv_mape_mean:.1f} ± {r.cv_mape_sd:.1f} | "
                         f"{r.cv_r2:.3f} | {r.d2_mape:.1f} | {r.d2_mape_publisher_weighted:.1f} | "
                         f"{r.d2_mdape:.1f} | {r.d2_mape_excl_sha512:.1f} | {r.d2_r2:.3f} |")
        lines.append("")
        lines.append("### Per-category model fit (OLS)\n")
        lines.append("| category | R² 20% test | sMAPE test % | CV sMAPE % | D2 sMAPE % |")
        lines.append("|---|---:|---:|---:|---:|")
        for _, r in met[(met.build == build) & (met.method == "ols")
                        & (~met.model.isin(["total", "total_portable", "additive"]))].iterrows():
            lines.append(f"| {r.model} | {r.r2_test:.3f} | {r.smape_test:.1f} | "
                         f"{r.cv_smape_mean:.1f} | {r.d2_smape:.1f} |")
        lines.append("")
        v = met[(met.build == build) & (met.model == "total_portable") & (met.method == "ols")]
        if len(v):
            lines.append(f"`total_portable` max VIF: {v.iloc[0].max_vif:.1f} "
                         f"({v.iloc[0].max_vif_feature}); coefficients are adjusted effects, "
                         "not marginal rates.\n")
    lines.append("`total` includes producer dummies (D1 only); `total_portable` omits producer so the "
                 "D2 validation is not an extrapolation on unseen producer levels. `additive` sums the "
                 "per-category models (negative category predictions clipped at zero).\n")
    (DER / "c2-model.md").write_text("\n".join(lines))

    fig, axes = plt.subplots(2, 2, figsize=(11, 9.4), dpi=160)
    for row, build in enumerate(("stock", "opt")):
        for col, model in enumerate(("total_portable", "additive")):
            ax = axes[row, col]
            p = pred[(pred.build == build) & (pred.model == model) & (pred.method == "ols")]
            for corpus, marker, color in (("D1", "o", "#1f77b4"), ("D2", "^", "#d62728")):
                q = p[p.corpus == corpus]
                if len(q):
                    ax.scatter(q.actual, q.predicted, s=14, marker=marker, alpha=0.65,
                               color=color, label=f"{corpus} ({len(q)})", edgecolors="none")
            lims = [max(min(p.actual.min(), p.predicted.min()) * 0.7, 1e4),
                    max(p.actual.max(), p.predicted.max()) * 1.4]
            ax.plot(lims, lims, "--", color="#555", linewidth=1)
            ax.set_xscale("log")
            ax.set_yscale("log")
            ax.set_xlim(lims)
            ax.set_ylim(lims)
            ax.set_xlabel("actual total cycles")
            ax.set_ylabel("predicted total cycles")
            ax.set_title(f"{BUILD_LABEL[build]} — {'direct total' if model == 'total_portable' else 'additive'}")
            ax.grid(alpha=0.25)
            ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(DER / "c2-pred-vs-actual.png")


def external_category_errors(bd: pd.DataFrame) -> None:
    """Median D1->D2 error of each per-category model (diagnostic for the external failure)."""
    specs = model_specs()
    rows = []
    for build in ("stock", "opt"):
        d1 = bd[(bd.corpus == "D1") & (bd.build == build)]
        d2 = bd[(bd.corpus == "D2") & (bd.build == build)]
        if not len(d2):
            continue
        for cat in ("hash", "parse", "rsa", "inflate", "text", "commit", "io", "other"):
            X = build_design(d1, specs[cat])
            beta = ols(X.to_numpy(float), category_target(d1, cat))
            X2 = build_design(d2, specs[cat])
            for c in X.columns:
                if c not in X2:
                    X2[c] = 0.0
            pred = X2[X.columns].to_numpy(float) @ beta
            act = category_target(d2, cat)
            err = 100 * (pred - act) / np.maximum(act, 1)
            rows.append({"build": build, "category": cat, "n_d2": len(d2),
                         "median_actual": float(np.median(act)),
                         "median_pred": float(np.median(pred)),
                         "median_error_pct": float(np.median(err)),
                         "mdape_pct": float(np.median(np.abs(err)))})
    pd.DataFrame(rows).to_csv(DER / "c2-external-category-errors.csv", index=False)

def d2_only_cv(bd: pd.DataFrame) -> None:
    """Diagnostic: 5-fold CV of the same model forms fitted on D2 itself (not external validity)."""
    d2 = bd[bd.corpus == "D2"]
    specs = model_specs()
    rows = []
    for build in ("stock", "opt"):
        b = d2[d2.build == build].reset_index(drop=True)
        if len(b) < 25:
            continue
        folds = list(KFold(5, shuffle=True, random_state=SEED).split(b))
        y = category_target(b, "total")
        for method in ("ols", "huber"):
            fit = ols if method == "ols" else huber_irls
            for name in ("total_portable", "additive"):
                pred = np.empty(len(b))
                for tr, te in folds:
                    if name == "total_portable":
                        Xtr = build_design(b.iloc[tr], specs[name])
                        Xte = build_design(b.iloc[te], specs[name])
                        for c in Xtr.columns:
                            if c not in Xte:
                                Xte[c] = 0.0
                        beta = fit(Xtr.to_numpy(float), y[tr])
                        pred[te] = Xte[Xtr.columns].to_numpy(float) @ beta
                    else:
                        total = np.zeros(len(te))
                        for c in ("hash", "parse", "rsa", "inflate", "text", "commit", "io"):
                            Xtr = build_design(b.iloc[tr], specs[c])
                            Xte = build_design(b.iloc[te], specs[c])
                            for col in Xtr.columns:
                                if col not in Xte:
                                    Xte[col] = 0.0
                            beta = fit(Xtr.to_numpy(float), category_target(b.iloc[tr], c))
                            total += np.maximum(Xte[Xtr.columns].to_numpy(float) @ beta, 0.0)
                        pred[te] = total
                rows.append({"build": build, "model": name, "method": method, "n": len(b),
                             "cv_mape": mape(y, pred), "cv_mdape": mdape(y, pred),
                             "cv_r2": r2(y, pred)})
    if not rows:
        return
    pd.DataFrame(rows).to_csv(DER / "c2-d2-only-cv.csv", index=False)
    with open(DER / "c2-model.md", "a") as f:
        f.write("\n## D2-only 5-fold CV (diagnostic, not external validity)\n\n")
        f.write("| build | model | method | n | CV MAPE % | CV MdAPE % | CV R² |\n")
        f.write("|---|---|---|---:|---:|---:|---:|\n")
        for r in rows:
            f.write(f"| {r['build']} | {r['model']} | {r['method']} | {r['n']} | {r['cv_mape']:.1f} | "
                    f"{r['cv_mdape']:.1f} | {r['cv_r2']:.3f} |\n")
        f.write("\nIf D2-only CV is much better than the D1→D2 external numbers, the functional "
                "form is adequate but the coefficients do not transfer across document families. "
                "OLS is distorted by the text-cost outlier; Huber is the robust reference.\n")

def external_coverage(bd: pd.DataFrame) -> pd.DataFrame:
    feats = ["file_bytes", "signed_bytes", "num_objects", "num_streams", "pages",
             "content_stream_compressed_bytes", "content_stream_inflated_bytes", "num_revisions"]
    d1 = bd[(bd.corpus == "D1") & (bd.build == "stock")].drop_duplicates("doc_id")
    d2 = bd[(bd.corpus == "D2") & (bd.build == "stock")].drop_duplicates("doc_id")
    rows = []
    for f in feats:
        lo, hi = d1[f].min(), d1[f].max()
        inside = ((d2[f] >= lo) & (d2[f] <= hi)).mean() * 100 if len(d2) else float("nan")
        rows.append({"feature": f, "d1_min": lo, "d1_max": hi, "d2_min": d2[f].min(),
                     "d2_max": d2[f].max(), "d2_inside_d1_pct": inside})
    out = pd.DataFrame(rows)
    out.to_csv(DER / "c2-external-coverage.csv", index=False)
    return out


def category_summary(bd: pd.DataFrame) -> None:
    b = bd[bd.guardrail_ok == 1]
    rows = []
    for (corpus, build), g in b.groupby(["corpus", "build"]):
        for c in CATEGORIES:
            rows.append({"corpus": corpus, "build": build, "category": c, "n": len(g),
                         "median_pct": g[f"pct_{c}"].median(),
                         "iqr_low": g[f"pct_{c}"].quantile(0.25),
                         "iqr_high": g[f"pct_{c}"].quantile(0.75),
                         "median_cycles": g[f"cycles_{c}"].median()})
    pd.DataFrame(rows).to_csv(DER / "c2-category-shares.csv", index=False)


def stock_vs_opt(bd: pd.DataFrame) -> None:
    b = bd[bd.guardrail_ok == 1]
    keys = ["corpus", "doc_id"]
    cols = ["file_bytes", "hash_alg", "key_bits"] + [f"cycles_{c}" for c in CATEGORIES] + \
        ["cycles_total", "hash_parse_pct"]
    st = b[b.build == "stock"].set_index(keys)[cols]
    op = b[b.build == "opt"].set_index(keys)[cols]
    j = st.join(op, lsuffix="_stock", rsuffix="_opt", how="inner").reset_index()
    j["total_reduction_pct"] = 100 * (j.cycles_total_stock - j.cycles_total_opt) / j.cycles_total_stock
    for c in CATEGORIES:
        j[f"reduction_{c}_pct"] = np.where(
            j[f"cycles_{c}_stock"] > 0,
            100 * (j[f"cycles_{c}_stock"] - j[f"cycles_{c}_opt"]) / j[f"cycles_{c}_stock"], np.nan)
    j.to_csv(DER / "c2-stock-vs-opt.csv", index=False)
    lines = ["# Stock zkPDF vs zkPDF-opt (same documents, profiled execute-only)\n",
             "Reduction = (stock − opt) / stock. Cycles are deterministic and load-independent.\n"]
    for corpus in ("D1", "D2", "pooled"):
        q = j if corpus == "pooled" else j[j.corpus == corpus]
        if not len(q):
            continue
        lines.append(f"## {corpus} ({len(q)} docs)\n")
        lines.append("| quantity | median | IQR |")
        lines.append("|---|---:|---|")
        for c, label in [("total_reduction_pct", "total cycles"),
                         ("reduction_hash_pct", "hash"), ("reduction_rsa_pct", "RSA"),
                         ("reduction_parse_pct", "parse"), ("reduction_inflate_pct", "inflate"),
                         ("reduction_text_pct", "text")]:
            v = q[c].dropna()
            lines.append(f"| {label} reduction % | {v.median():.1f} | "
                         f"{v.quantile(0.25):.1f}–{v.quantile(0.75):.1f} |")
        lines.append(f"| hash+parse share % stock → opt | "
                     f"{q.hash_parse_pct_stock.median():.1f} → {q.hash_parse_pct_opt.median():.1f} | |")
        lines.append("")
    lines.append("## By algorithm / key class (pooled)\n")
    lines.append("| key_bits | hash | n | total reduction % median | hash reduction % median | RSA reduction % median |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for (kb, ha), q in j.groupby(["key_bits_stock", "hash_alg_stock"]):
        lines.append(f"| {kb} | {ha} | {len(q)} | {q.total_reduction_pct.median():.1f} | "
                     f"{q.reduction_hash_pct.median():.1f} | {q.reduction_rsa_pct.median():.1f} |")
    lines.append("")
    (DER / "c2-stock-vs-opt.md").write_text("\n".join(lines))


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return float("nan"), float("nan")
    z = 1.96
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return 100 * (centre - half), 100 * (centre + half)


def nan_pct(a: np.ndarray, q: float) -> float:
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    return float(np.percentile(a, q)) if len(a) else float("nan")


def four_param_logistic(x: np.ndarray, A: float, L: float, k: float, x0: float) -> np.ndarray:
    return A + (L - A) / (1 + np.exp(-k * (x - x0)))


def fit_crossover(x: np.ndarray, y: np.ndarray, p0: list[float] | None = None) -> dict:
    if p0 is None:
        sign = 1.0 if np.corrcoef(x, y)[0, 1] >= 0 else -1.0
        p0 = [max(min(y.min(), 0.4), 0.02), min(max(y.max(), 0.7), 0.99), sign, np.median(x)]
    try:
        popt = least_squares(
            lambda p: four_param_logistic(x, *p) - y, p0,
            bounds=([0.0, 0.0, -30.0, 2.0], [1.0, 1.0, 30.0, 8.5]), max_nfev=1000).x
        resid = y - four_param_logistic(x, *popt)
        r2v = 1 - (resid @ resid) / max(((y - y.mean()) ** 2).sum(), 1e-12)
    except Exception:
        return {"A": np.nan, "L": np.nan, "k": np.nan, "x0": np.nan, "r2": np.nan,
                "crossover_bytes": np.nan}
    A, L, k, x0 = popt
    cross = np.nan
    if min(A, L) < 0.6 < max(A, L):
        cross = x0 - math.log((L - 0.6) / (0.6 - A)) / k
    return {"A": A, "L": L, "k": k, "x0": x0, "r2": r2v,
            "crossover_bytes": 10 ** cross if np.isfinite(cross) else np.nan}


def h1p(bd: pd.DataFrame) -> None:
    ok = bd[bd.guardrail_ok == 1].copy()
    rows, cross_rows = [], []
    bins = [0, 10 * 1024, 32 * 1024, 100 * 1024, 250 * 1024, 1024 * 1024, 4 * 1024 * 1024, 1e12]
    labels = ["<10 KiB", "10–32 KiB", "32–100 KiB", "100–250 KiB", "250 KiB–1 MiB",
              "1–4 MiB", ">4 MiB"]
    rng = np.random.default_rng(SEED)
    for build in ("stock", "opt"):
        for corpus in ("D1", "D2", "pooled"):
            b = ok[ok.build == build]
            if corpus != "pooled":
                b = b[b.corpus == corpus]
            if len(b) < 8:
                continue
            x = np.log10(b["file_bytes"].to_numpy(float))
            y = (b["hash_parse_pct"] / 100).to_numpy(float)
            fit = fit_crossover(x, y)
            warm = [fit["A"], fit["L"], fit["k"], fit["x0"]]
            cross_rows.append({"build": build, "corpus": corpus, "n": len(b),
                               "direction": "increasing" if fit["k"] > 0 else "decreasing", **fit})
            draws, crosses = [], []
            for _ in range(H1_BSTRAP):
                idx = rng.integers(0, len(b), len(b))
                f = fit_crossover(x[idx], y[idx], p0=warm)
                draws.append(four_param_logistic(np.linspace(3, 8, 120), f["A"], f["L"], f["k"], f["x0"]))
                crosses.append(f["crossover_bytes"])
            draws = np.array(draws)
            np.savez(DER / f"c2-h1p-band-{build}-{corpus}.npz",
                     x=np.linspace(3, 8, 120), median=np.nanmedian(draws, axis=0),
                     lo=np.nanpercentile(draws, 2.5, axis=0),
                     hi=np.nanpercentile(draws, 97.5, axis=0),
                     cross_lo=nan_pct(crosses, 2.5), cross_hi=nan_pct(crosses, 97.5),
                     cross_median=nan_pct(crosses, 50))
            for i in range(len(bins) - 1):
                q = b[(b.file_bytes >= bins[i]) & (b.file_bytes < bins[i + 1])]
                if not len(q):
                    continue
                vals = q["hash_parse_pct"].to_numpy(float)
                bs = np.array([np.median(rng.choice(vals, len(vals))) for _ in range(BSTRAP)])
                rows.append({"build": build, "corpus": corpus, "bin": labels[i], "n": len(q),
                             "median_hash_parse_pct": float(np.median(vals)),
                             "ci_low": float(np.percentile(bs, 2.5)),
                             "ci_high": float(np.percentile(bs, 97.5)),
                             "median_bytes": float(np.median(q.file_bytes))})
    pd.DataFrame(rows).to_csv(DER / "c2-h1p-bins.csv", index=False)
    cross = pd.DataFrame(cross_rows)
    cross.to_csv(DER / "c2-h1p-crossover.csv", index=False)

    lines = ["# H1′: hash + parse share vs file size\n",
             "Share = (hash + parse) / total zkVM cycles. Curves are 4-parameter logistic in "
             f"log10(file bytes), bootstrap {H1_BSTRAP}; bins are median shares with bootstrap CIs. "
             "D1 and D2 are fitted separately because they are different document families; the "
             "pooled fit is shown to demonstrate that pooling is invalid here.\n",
             "## Crossover (share = 60%)\n",
             "| build | corpus | n | direction | 60% crossing | bootstrap 95% CI | A | L | R² |",
             "|---|---|---:|---|---:|---|---:|---:|---:|"]
    for _, r in cross.iterrows():
        z = np.load(DER / f"c2-h1p-band-{r.build}-{r.corpus}.npz")
        if np.isfinite(r.crossover_bytes):
            label = "downward" if r.direction == "decreasing" else "upward"
            cs = f"{label} at {r.crossover_bytes / 1024:.0f} KiB"
        else:
            cs = "none"
        ci = (f"{z['cross_lo'] / 1024:.0f}–{z['cross_hi'] / 1024:.0f} KiB"
              if np.isfinite(r.crossover_bytes) and np.isfinite(z["cross_lo"])
              and np.isfinite(z["cross_hi"]) else "—")
        lines.append(f"| {r.build} | {r.corpus} | {int(r.n)} | {r.direction} | {cs} | {ci} | "
                     f"{r.A:.2f} | {r.L:.2f} | {r.r2:.2f} |")
    lines.append("")
    lines.append("## H1′ threshold at ≥ 250 KiB\n")
    lines.append("| build | corpus | n | share ≥ 60% | Wilson 95% CI | median share |")
    lines.append("|---|---|---:|---:|---|---:|")
    thr = {}
    for build in ("stock", "opt"):
        for corpus in ("D1", "D2", "pooled"):
            q = ok[ok.build == build]
            if corpus != "pooled":
                q = q[q.corpus == corpus]
            q = q[q.file_bytes >= 250 * 1024]
            if not len(q):
                continue
            k = int((q.hash_parse_pct >= 60).sum())
            lo, hi = wilson(k, len(q))
            thr[(build, corpus)] = (len(q), 100 * k / len(q), q.hash_parse_pct.median())
            lines.append(f"| {build} | {corpus} | {len(q)} | {100 * k / len(q):.0f}% | "
                         f"{lo:.0f}–{hi:.0f}% | {q.hash_parse_pct.median():.1f}% |")
    lines.append("")
    lines.append("## Binned medians\n")
    bt = pd.DataFrame(rows)
    for build in ("stock", "opt"):
        lines.append(f"### {build}\n")
        lines.append("| bin | D1 n | D1 median % (95% CI) | D2 n | D2 median % (95% CI) |")
        lines.append("|---|---:|---|---:|---|")
        for lab in labels:
            def fmt(corpus):
                q = bt[(bt.build == build) & (bt.corpus == corpus) & (bt.bin == lab)]
                if not len(q):
                    return "0 | —"
                r = q.iloc[0]
                return f"{int(r.n)} | {r.median_hash_parse_pct:.1f} ({r.ci_low:.1f}–{r.ci_high:.1f})"
            lines.append(f"| {lab} | {fmt('D1')} | {fmt('D2')} |")
        lines.append("")
    def thr_s(build: str, corpus: str) -> str:
        n, pct, med = thr.get((build, corpus), (0, float("nan"), float("nan")))
        return f"{pct:.0f}% of {n} docs (median {med:.1f}%)"

    lines.append(f"At ≥ 250 KiB, hash+parse is ≥ 60% for {thr_s('stock', 'D1')} on D1-stock, "
                 f"{thr_s('opt', 'D1')} on D1-opt, {thr_s('stock', 'D2')} on D2-stock and "
                 f"{thr_s('opt', 'D2')} on D2-opt. H1′ as stated therefore holds for stock zkPDF on "
                 "the D1 transcripts but not for opt zkPDF (the precompiles remove hash/RSA cycles) "
                 "and not for D2, where text extraction dominates large bulletins. On D2 the fitted "
                 "share *decreases* with size (the pathological text cost grows faster than hash+parse), "
                 "so there is no upward crossover; the D2 logistic R² is low and the bin medians are the "
                 "trustworthy summary. The crossover is family- and build-specific; see "
                 "`c2-breakdown.csv` for the category shares.\n")
    (DER / "c2-h1p.md").write_text("\n".join(lines))

    fig, axes = plt.subplots(1, 2, figsize=(12, 5.2), dpi=170, sharey=True)
    for ax, build in zip(axes, ("stock", "opt")):
        for corpus, color in (("D1", "#1f77b4"), ("D2", "#d62728")):
            b = ok[(ok.build == build) & (ok.corpus == corpus)]
            if not len(b):
                continue
            ax.scatter(b.file_bytes, b.hash_parse_pct, s=14, alpha=0.45, color=color,
                       label=f"{corpus} docs", edgecolors="none")
            zf = DER / f"c2-h1p-band-{build}-{corpus}.npz"
            if zf.exists():
                z = np.load(zf)
                ax.plot(10 ** z["x"], 100 * z["median"], color=color, linewidth=2,
                        label=f"{corpus} fit")
                ax.fill_between(10 ** z["x"], 100 * z["lo"], 100 * z["hi"], color=color,
                                alpha=0.15, linewidth=0)
        ax.axhline(60, color="#333", linestyle="--", linewidth=1)
        ax.set_xscale("log")
        ax.set_xlabel("file size (bytes)")
        ax.set_ylabel("(hash + parse) / total cycles (%)" if build == "stock" else "")
        ax.set_ylim(0, 100)
        ax.set_title(BUILD_LABEL[build])
        ax.grid(alpha=0.25)
        ax.legend(fontsize=7, loc="upper left")
    fig.tight_layout()
    fig.savefig(DER / "c2-h1p-crossover.png")

def breakdown_plot(bd: pd.DataFrame) -> None:
    b = bd[bd.guardrail_ok == 1]
    fig, axes = plt.subplots(1, 2, figsize=(12, 9), dpi=150, sharey=False)
    for ax, build in zip(axes, ("stock", "opt")):
        sub = b[b.build == build].sort_values(["corpus", "file_bytes"])
        ylabels = []
        for i, (_, r) in enumerate(sub.iterrows()):
            left = 0.0
            for c in CATEGORIES:
                pct = float(r[f"pct_{c}"])
                if pct > 0:
                    ax.barh(i, pct, left=left, color=COLORS[c], edgecolor="white", linewidth=0.2)
                left += pct
            ylabels.append(f"{r.doc_id} ({r.file_bytes / 1024:.0f} KiB)")
        ax.set_yticks(range(len(ylabels)))
        ax.set_yticklabels(ylabels, fontsize=3.5)
        ax.invert_yaxis()
        ax.set_xlim(0, 100)
        ax.set_title(f"{BUILD_LABEL[build]} ({len(sub)} docs)")
        ax.set_xlabel("share of cycles (%)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[c]) for c in CATEGORIES]
    fig.legend(handles, CATEGORIES, ncol=len(CATEGORIES), loc="lower center", fontsize=7)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(DER / "c2-breakdown.png")

def main() -> None:
    runs = load_runs()
    d1f, d2f = feature_tables()
    feats = {**d1f, **d2f}
    pv = public_values(runs)
    check_public_values(pv)
    bd = breakdown(runs, feats)
    bd.to_csv(DER / "c2-breakdown.csv", index=False)
    det = determinism(runs)
    det.to_csv(DER / "c2-determinism.csv", index=False)
    claims = list(csv.DictReader(open(CLAIMS, newline="")))
    tab, udf = usability(claims, runs)
    write_usability(udf, tab)
    print(f"breakdown: {len(bd)} doc-builds, {bd.corpus.value_counts().to_dict()}")
    print(f"determinism: {len(det)} doc-builds with 2 reps; "
          f"cycles equal {int(det.cycles_equal.sum())}/{len(det)}; regions equal "
          f"{int(det.regions_equal.sum())}/{len(det)}")
    print(f"guardrail violations: {int((bd.guardrail_ok == 0).sum())}")
    if not len(det):
        print("WARNING: no 2-rep determinism rows yet")
    coef, met, pred = run_models(bd, d2f)
    write_model_outputs(coef, met, pred)
    d2_only_cv(bd)
    external_category_errors(bd)
    h1p(bd)
    stock_vs_opt(bd)
    category_summary(bd)
    cov = external_coverage(bd)
    breakdown_plot(bd)
    print(met[(met.model.isin(["total_portable", "additive"])) & (met.method == "ols")][
        ["build", "model", "r2_test", "mape_test", "cv_mape_mean", "d2_mape",
         "d2_mape_publisher_weighted"]].to_string(index=False))
    print("wrote results/derived/c2-*")


if __name__ == "__main__":
    main()
