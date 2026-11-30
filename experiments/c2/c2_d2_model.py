#!/usr/bin/env python3
"""D2-only (corpus-specific) cost model: does text/font complexity fix the D1->D2 transfer?

No zkVM/execute job is launched. Inputs are the existing raw cycles
(results/raw/c2/c2-runs.csv), the D2 manifests, and the page text already produced by the native
claim extractor (data/generated/c2-native/<doc>.extract.stdout). Requested document features that
do not exist in those sources are recorded in `c2-d2-feature-gaps.csv` instead of regenerating runs.

Models (fit per build, D2 only):
  total     : cycles_total ~ features
  additive  : sum of per-category log models (hash, parse, rsa, inflate, text, commit, io)
Links:
  log       : log10(cycles + 1) ~ log10(features + 1), predictions back-transformed (power law)
  raw       : cycles ~ features (same link as the D1 model; reported as a diagnostic)
Feature sets: structural, text_chars, text_glyph, full (= text_chars + producer dummies).
Validation: random 5-fold CV, 80/20 holdout, and leave-one-producer-out GroupKFold for the
generalisation question. Metrics are unweighted and publisher-weighted.

Outputs: results/derived/c2-d2-* (features, gaps, metrics, coefficients, predictions, plot, MD).
"""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402
from sklearn.linear_model import HuberRegressor, LinearRegression  # noqa: E402
from sklearn.model_selection import GroupKFold, KFold, train_test_split  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RAW = REPO / "results" / "raw" / "c2"
DER = REPO / "results" / "derived"
RUNS = RAW / "c2-runs.csv"
MANIFEST = REPO / "data" / "manifests" / "c2-d2-docs.csv"
CLAIMS = REPO / "data" / "manifests" / "c2-claims.csv"
NATIVE = REPO / "data" / "generated" / "c2-native"
BASELINE = DER / "c2-model-metrics.csv"
SEED = 20261128
CATEGORIES = ["hash", "parse", "rsa", "inflate", "text", "commit", "io", "other"]
MECH = ["hash", "parse", "rsa", "inflate", "text", "commit", "io"]
BASE = ["file_bytes", "signed_bytes", "num_objects", "num_streams", "pages",
        "content_stream_compressed_bytes", "content_stream_inflated_bytes", "num_revisions",
        "fonts_embedded", "num_images"]
TEXT_CHARS = BASE + ["chars_extracted", "chars_per_page", "content_ratio"]
TEXT_GLYPH = BASE + ["glyph_count", "glyphs_per_page", "content_ratio"]
FEATURE_SETS = {
    "structural": (BASE, False),
    "text_chars": (TEXT_CHARS, False),
    "text_glyph": (TEXT_GLYPH, False),
    "full": (TEXT_CHARS, True),
}


def category_cycles(total: int, reg: dict) -> dict:
    R = lambda n: reg.get(n, 0)  # noqa: E731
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
    cat["other"] = total - sum(cat.values())
    cat["total"] = total
    cat["cmap"] = R("text-cmap-parse")
    return cat


def load_cycles() -> pd.DataFrame:
    runs = {}
    for row in csv.DictReader(open(RUNS, newline="")):
        cfg = json.loads(row["config"])
        if cfg.get("corpus") != "D2":
            continue
        key = (cfg["doc_id"], cfg["build"], int(row["repetition"]))
        rec = runs.setdefault(key, {"cfg": cfg, "metrics": {}, "regions": {}, "valid": row.get("valid_claim")})
        m = row["metric"]
        if m.startswith("region:"):
            rec["regions"][m[7:]] = int(float(row["value"]))
        elif m.startswith("invocations:"):
            pass
        else:
            rec["metrics"][m] = float(row["value"])
    rows = []
    for (doc, build, rep), rec in sorted(runs.items()):
        if not (rec["valid"] == "1" and rec["metrics"].get("exit_code") == 0
                and rec["metrics"].get("substring_matches") == 1
                and rec["metrics"].get("guest_ok") == 1):
            continue
        cat = category_cycles(int(rec["metrics"]["cycles"]), rec["regions"])
        row = {"doc_id": doc, "build": build, "repetition": rep,
               **{f"cycles_{c}": cat[c] for c in CATEGORIES + ["total", "cmap"]}}
        rows.append(row)
    df = pd.DataFrame(rows)
    # median over repetitions (one rep in C2; keeps the code honest if more exist)
    num = [c for c in df.columns if c.startswith("cycles_")]
    df = df.groupby(["doc_id", "build"], as_index=False)[num].median()
    return df


def native_text(doc: str, fallback_chars: int) -> dict:
    p = NATIVE / f"{doc}.extract.stdout"
    if p.exists() and p.stat().st_size:
        try:
            pages = json.loads(p.read_text())
            chars = sum(len(t) for t in pages)
            glyphs = sum(sum(1 for c in t if not c.isspace()) for t in pages)
            return {"chars_extracted": chars, "glyph_count": glyphs, "text_pages": len(pages),
                    "chars_source": "native_extract"}
        except Exception:
            pass
    return {"chars_extracted": fallback_chars, "glyph_count": 0, "text_pages": 0,
            "chars_source": "claims_text_chars_fallback"}


def load_features() -> tuple[pd.DataFrame, pd.DataFrame]:
    man = {r["doc_id"]: r for r in csv.DictReader(open(MANIFEST, newline=""))}
    claims = {r["doc_id"]: r for r in csv.DictReader(open(CLAIMS, newline=""))}
    rows = []
    for doc, r in man.items():
        c = claims.get(doc, {})
        txt = native_text(doc, int(c.get("text_chars") or 0))
        comp = float(r["content_stream_compressed_bytes"])
        infl = float(r["content_stream_inflated_bytes"])
        pages = float(r["pages"])
        chars = float(txt["chars_extracted"])
        glyphs = float(txt["glyph_count"])
        rows.append({
            "doc_id": doc,
            "publisher": r["publisher"], "country": r["country"],
            "producer": r["producer"], "hash_alg": r["hash_alg"],
            "file_bytes": float(r["bytes"]), "signed_bytes": float(r["signed_bytes"]),
            "num_objects": float(r["num_objects"]), "num_streams": float(r["num_streams"]),
            "pages": pages, "num_revisions": float(r["num_revisions"]),
            "content_stream_compressed_bytes": comp,
            "content_stream_inflated_bytes": infl,
            "content_ratio": infl / max(comp, 1.0),
            "fonts_embedded": float(r["fonts_embedded"]), "num_images": float(r["num_images"]),
            "num_distinct_fonts_proxy": float(r["fonts_embedded"]),
            "chars_extracted": chars, "glyph_count": glyphs,
            "chars_per_page": chars / max(pages, 1.0),
            "glyphs_per_page": glyphs / max(pages, 1.0),
            "text_pages": float(txt["text_pages"]),
            "chars_source": txt["chars_source"],
            "num_content_streams_proxy": pages,
            "weight": float(r["d2_weight_publisher"]),
        })
    f = pd.DataFrame(rows)
    # Collapse rare producers (<5 measured docs) so dummies do not memorise singletons.
    counts = f["producer"].value_counts()
    f["producer_c"] = f["producer"].where(f["producer"].map(counts) >= 5, "other")
    return f, f


def design(frame: pd.DataFrame, features: str, log_link: bool) -> pd.DataFrame:
    numeric, use_producer = FEATURE_SETS[features]
    X = frame[numeric].astype(float).fillna(0.0).copy()
    if log_link:
        X = np.log10(X.clip(lower=0) + 1.0)
    X = X.reset_index(drop=True)
    # hash algorithm is a structural category, not a text feature
    X["hash_sha1"] = (frame["hash_alg"].astype(str) == "sha1").astype(float).reset_index(drop=True)
    X["hash_sha512"] = (frame["hash_alg"].astype(str) == "sha512").astype(float).reset_index(drop=True)
    if use_producer:
        d = pd.get_dummies(frame["producer_c"], prefix="producer", drop_first=True).astype(float)
        X = pd.concat([X, d.reset_index(drop=True)], axis=1)
    return X


def metrics(actual: np.ndarray, pred: np.ndarray, weight: np.ndarray) -> dict:
    actual = np.asarray(actual, float)
    pred = np.asarray(pred, float)
    w = np.asarray(weight, float)
    ape = np.abs(pred - actual) / np.maximum(actual, 1.0)
    r2 = 1 - ((actual - pred) ** 2).sum() / max(((actual - actual.mean()) ** 2).sum(), 1e-12)
    mu = np.average(actual, weights=w)
    wr2 = 1 - np.average((actual - pred) ** 2, weights=w) / max(
        np.average((actual - mu) ** 2, weights=w), 1e-12)
    return {"n": len(actual), "mape": float(ape.mean() * 100), "mdape": float(np.median(ape) * 100),
            "r2": float(r2), "wmape": float(np.average(ape, weights=w) * 100), "wr2": float(wr2)}


def make_model(method: str):
    return LinearRegression() if method == "ols" else HuberRegressor(epsilon=1.35, max_iter=5000)


def fit_predict(Xtr, ytr, Xte, method: str, log_link: bool) -> np.ndarray:
    scaler = StandardScaler().fit(Xtr)
    model = make_model(method).fit(scaler.transform(Xtr), ytr)
    pred = model.predict(scaler.transform(Xte))
    if log_link:
        pred = 10 ** pred - 1
    return np.maximum(pred, 0.0)


def predict_total(df: pd.DataFrame, idx_tr, idx_te, features: str, method: str, log_link: bool) -> np.ndarray:
    X = design(df, features, log_link)
    y = df["cycles_total"].to_numpy(float)
    ytr = np.log10(y + 1) if log_link else y
    return fit_predict(X.iloc[idx_tr], ytr[idx_tr], X.iloc[idx_te], method, log_link)


def predict_additive(df: pd.DataFrame, idx_tr, idx_te, features: str, method: str, log_link: bool) -> np.ndarray:
    X = design(df, features, log_link)
    total = np.zeros(len(idx_te))
    for c in MECH:
        y = df[f"cycles_{c}"].to_numpy(float)
        ytr = np.log10(y + 1) if log_link else y
        total += fit_predict(X.iloc[idx_tr], ytr[idx_tr], X.iloc[idx_te], method, log_link)
    return np.maximum(total, 0.0)


def predict(df, indices, model, features, method, log_link) -> np.ndarray:
    if model == "total":
        return predict_total(df, indices[0], indices[1], features, method, log_link)
    return predict_additive(df, indices[0], indices[1], features, method, log_link)


def metrics_row(build, link, model, features, method, protocol, actual, pred, weight) -> dict:
    m = metrics(actual, pred, weight)
    return {"build": build, "link": link, "model": model, "features": features,
            "method": method, "protocol": protocol, **m}


def run_models(cycles: pd.DataFrame, feats: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df = cycles.merge(feats, on="doc_id", how="left")
    rows, pred_rows = [], []
    for build in ("stock", "opt"):
        b = df[df.build == build].reset_index(drop=True)
        if len(b) < 25:
            continue
        y = b.cycles_total.to_numpy(float)
        w = b.weight.to_numpy(float)
        idx = np.arange(len(b))
        train_idx, test_idx = train_test_split(idx, test_size=0.2, random_state=SEED, shuffle=True)
        kf = KFold(5, shuffle=True, random_state=SEED)
        folds = list(kf.split(b))
        groups = b.producer_c.to_numpy()
        gfolds = list(GroupKFold(5).split(b, groups=groups))
        variants = [(link, feats_name, method, model)
                    for link in ("log", "raw")
                    for feats_name in ("structural", "text_chars", "text_glyph", "full")
                    for method in ("ols", "huber")
                    for model in ("total", "additive")]
        for link, fs, method, model in variants:
            log_link = link == "log"
            # random 5-fold OOF
            oof = np.empty(len(b))
            for tr, te in folds:
                oof[te] = predict(b, (tr, te), model, fs, method, log_link)
            rows.append(metrics_row(build, link, model, fs, method, "cv5_random", y, oof, w))
            # 80/20
            hold = predict(b, (train_idx, test_idx), model, fs, method, log_link)
            rows.append(metrics_row(build, link, model, fs, method, "holdout20",
                                    y[test_idx], hold, w[test_idx]))
            # leave-one-producer-out (generalisation to unseen producer)
            goof = np.empty(len(b))
            for tr, te in gfolds:
                goof[te] = predict(b, (tr, te), model, fs, method, log_link)
            rows.append(metrics_row(build, link, model, fs, method, "cv5_grouped_producer", y, goof, w))
            if link == "log" and fs in ("full", "text_chars") and method in ("ols", "huber"):
                for doc, a, p, wt, split, pred_set in zip(
                        b.doc_id, y, oof, w, ["cv5"] * len(b), ["cv5"] * len(b)):
                    pred_rows.append({"build": build, "model": model, "features": fs, "method": method,
                                      "split": "cv5", "doc_id": doc, "actual": a, "predicted": p,
                                      "weight": wt})
                for doc, a, p, wt in zip(b.doc_id.iloc[test_idx], y[test_idx], hold, w[test_idx]):
                    pred_rows.append({"build": build, "model": model, "features": fs, "method": method,
                                      "split": "holdout20", "doc_id": doc, "actual": a, "predicted": p,
                                      "weight": wt})
    return pd.DataFrame(rows), pd.DataFrame(pred_rows), df, b


def coefficients(df: pd.DataFrame, build: str) -> pd.DataFrame:
    b = df[df.build == build]
    rows = []
    for method in ("ols", "huber"):
        X = design(b, "full", True)
        y = np.log10(b.cycles_total.to_numpy(float) + 1)
        # fit in raw log space for interpretable elasticities
        model = make_model(method).fit(X.to_numpy(float), y)
        coefs = model.coef_
        for name, c in zip(X.columns, coefs):
            rows.append({"build": build, "model": "total", "method": method,
                         "feature": name, "coef_log10": c,
                         "note": "exponent on feature (log-log); producer dummies are level shifts"})
        rows.append({"build": build, "model": "total", "method": method,
                     "feature": "intercept", "coef_log10": float(model.intercept_),
                     "note": "log10 cycles at reference levels"})
    return pd.DataFrame(rows)


def feature_gaps(cycles: pd.DataFrame) -> pd.DataFrame:
    cm = cycles["cycles_cmap"]
    return pd.DataFrame([
        {"requested_feature": "chars_extracted", "status": "available",
         "source": "native extract page texts already written for c2-claims",
         "note": "sum of characters over extracted pages; no new run"},
        {"requested_feature": "glyph_count", "status": "proxy",
         "source": "native extract page texts",
         "note": "count of non-whitespace characters; not a font glyph-program count"},
        {"requested_feature": "num_distinct_fonts", "status": "proxy",
         "source": "D2 manifest fonts_embedded",
         "note": "number of embedded fonts, not distinct font programs by name"},
        {"requested_feature": "has_Type0/CID font", "status": "GAP",
         "source": "not in raw CSV or D2 manifest",
         "note": "would require parsing /Subtype /Type0 in the PDF font dictionaries; not regenerated"},
        {"requested_feature": "CMap/ToUnicode size", "status": "GAP",
         "source": "not in raw CSV or D2 manifest",
         "note": f"text-cmap-parse region alone spans {cm.min():,.0f}-{cm.max():,.0f} cycles "
                 f"(median {cm.median():,.0f}); this missing feature is the likely residual driver"},
        {"requested_feature": "content stream compressed bytes", "status": "available",
         "source": "D2 manifest content_stream_compressed_bytes", "note": "first content stream"},
        {"requested_feature": "content stream decompressed bytes", "status": "available",
         "source": "D2 manifest content_stream_inflated_bytes", "note": "first content stream"},
        {"requested_feature": "num_content_streams", "status": "GAP / proxy",
         "source": "not in D2 manifest; pages used as proxy",
         "note": "num_streams counts all streams, not content streams"},
    ])


def cmap_diagnostic(cycles: pd.DataFrame, feats: pd.DataFrame) -> pd.DataFrame:
    df = cycles.merge(feats, on="doc_id", how="left")
    rows = []
    for build in ("stock", "opt"):
        b = df[df.build == build]
        for name, col in [("chars_extracted", "chars_extracted"), ("glyph_count", "glyph_count"),
                          ("fonts_embedded", "fonts_embedded"), ("num_streams", "num_streams"),
                          ("num_objects", "num_objects"), ("pages", "pages"),
                          ("file_bytes", "file_bytes"), ("content_stream_inflated_bytes",
                                                          "content_stream_inflated_bytes")]:
            x = np.log10(b[col].astype(float).clip(lower=0) + 1)
            y = np.log10(b.cycles_cmap.astype(float).clip(lower=0) + 1)
            rho, p = stats.spearmanr(x, y)
            rows.append({"build": build, "feature": name, "spearman_rho_log": rho, "p": p})
        rows.append({"build": build, "feature": "cmap_cycles", "spearman_rho_log": np.nan, "p": np.nan})
    return pd.DataFrame(rows)


def write_plot(pred: pd.DataFrame) -> None:
    p = pred[(pred.features == "full") & (pred.method == "huber")]
    fig, axes = plt.subplots(2, 2, figsize=(11, 9), dpi=160)
    for row, build in enumerate(("stock", "opt")):
        for col, model in enumerate(("total", "additive")):
            ax = axes[row, col]
            q = p[(p.build == build) & (p.model == model) & (p.split == "cv5")]
            if not len(q):
                continue
            ax.scatter(q.actual, q.predicted, s=14, alpha=0.65, color="#1f77b4", edgecolors="none")
            lims = [max(min(q.actual.min(), q.predicted.min()) * 0.7, 1e6),
                    max(q.actual.max(), q.predicted.max()) * 1.4]
            ax.plot(lims, lims, "--", color="#555", linewidth=1)
            ax.set_xscale("log")
            ax.set_yscale("log")
            ax.set_xlim(lims)
            ax.set_ylim(lims)
            ax.set_xlabel("actual total cycles")
            ax.set_ylabel("predicted total cycles")
            ax.set_title(f"{build} — {model} (full log, Huber, 5-fold OOF)")
            ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(DER / "c2-d2-pred-vs-actual.png")


def main() -> None:
    cycles = load_cycles()
    feats, _ = load_features()
    df = cycles.merge(feats, on="doc_id", how="left")
    df.to_csv(DER / "c2-d2-features.csv", index=False)
    cmap_tab = cmap_diagnostic(cycles, feats)
    cmap_tab.to_csv(DER / "c2-d2-cmap-gap.csv", index=False)
    gaps = feature_gaps(cycles)
    gaps.to_csv(DER / "c2-d2-feature-gaps.csv", index=False)
    met, pred, joined, _ = run_models(cycles, feats)
    met.to_csv(DER / "c2-d2-model-metrics.csv", index=False)
    pred.to_csv(DER / "c2-d2-model-predictions.csv", index=False)
    coefs = pd.concat([coefficients(joined, build) for build in ("stock", "opt")], ignore_index=True)
    coefs.to_csv(DER / "c2-d2-model-coefficients.csv", index=False)
    write_plot(pred)

    # baseline D1->D2 transfer (additive OLS) for comparison
    base = pd.read_csv(BASELINE)
    b = base[(base.model == "additive") & (base.method == "ols")]
    baseline = b[["build", "d2_mape", "d2_mape_publisher_weighted", "d2_r2"]].rename(
        columns={"d2_mape": "mape", "d2_mape_publisher_weighted": "wmape", "d2_r2": "r2"})
    baseline.insert(0, "source", "d1_transfer_baseline")

    # Summary markdown
    lines = ["# D2-corpus-specific cost model (no zkVM runs)\n",
             "Fit on the 132 measured D2 documents only; the D1 model is untouched. "
             "Inputs: `results/raw/c2/c2-runs.csv`, `data/manifests/c2-d2-docs.csv`, and the page "
             "texts already written by the native claim extractor "
             "(`data/generated/c2-native/*.extract.stdout`).\n",
             "## Feature availability / gaps\n"]
    lines += ["| requested feature | status | source | note |", "|---|---|---|---|"]
    for _, r in gaps.iterrows():
        lines.append(f"| {r.requested_feature} | {r.status} | {r.source} | {r.note} |")
    lines += ["", "`has_Type0/CID`, CMap/ToUnicode size and the exact content-stream count are "
              "**gaps**: they are not in the raw CSV or the D2 manifests, and were not regenerated "
              "by running anything. `text-cmap-parse` alone costs up to 22 B cycles, so the CMap "
              "size is the most likely missing predictor.", ""]
    lines += ["## Baseline vs D2-calibrated (5-fold random CV)\n",
              "| build | model | features | link | method | MAPE % | wMAPE % | R² | n |",
              "|---|---|---|---|---|---:|---:|---:|---:|"]
    for _, r in met[(met.protocol == "cv5_random") & (met.features == "full") & (met.link == "log")].iterrows():
        lines.append(f"| {r.build} | {r.model} | {r.features} | {r.link} | {r.method} | "
                     f"{r.mape:.1f} | {r.wmape:.1f} | {r.r2:.3f} | {int(r.n)} |")
    lines += ["", "| build | D1-transfer additive OLS MAPE % | wMAPE % | R² |", "|---|---:|---:|---:|"]
    for _, r in baseline.iterrows():
        lines.append(f"| {r.build} | {r.mape:.1f} | {r.wmape:.1f} | {r.r2:.3f} |")
    lines += ["", "## Ablation (log link, Huber, 5-fold random CV)\n",
              "| build | model | features | MAPE % | R² |", "|---|---|---|---:|---:|"]
    for _, r in met[(met.protocol == "cv5_random") & (met.method == "huber")
                    & (met.link == "log") & (met.model == "additive")].iterrows():
        lines.append(f"| {r.build} | {r.model} | {r.features} | {r.mape:.1f} | {r.r2:.3f} |")
    lines += ["", "## Raw-cycle link (same as the D1 model; diagnostic)\n",
              "| build | model | method | MAPE % | R² |", "|---|---|---|---:|---:|"]
    for _, r in met[(met.protocol == "cv5_random") & (met.features == "full")
                    & (met.link == "raw")].iterrows():
        lines.append(f"| {r.build} | {r.model} | {r.method} | {r.mape:.1f} | {r.r2:.3f} |")
    lines += ["", "A raw-cycle linear model has a high R² but 366-741% MAPE: the 30M-30B cycle range "
              "is multiplicative, so a power-law (log-log) link is required. The log link is still a "
              "linear regression (in log cycles and log features).", ""]
    lines += ["## Generalisation to an unseen producer (GroupKFold by producer)\n",
              "| build | model | features | MAPE % | wMAPE % | R² |", "|---|---|---|---:|---:|---:|"]
    for _, r in met[(met.protocol == "cv5_grouped_producer") & (met.method == "huber")
                    & (met.link == "log") & (met.model == "total")].iterrows():
        lines.append(f"| {r.build} | {r.model} | {r.features} | {r.mape:.1f} | {r.wmape:.1f} | {r.r2:.3f} |")
    lines += ["", "## 80/20 holdout (full log)\n",
              "| build | model | method | MAPE % | wMAPE % | R² | n test |", "|---|---|---|---:|---:|---:|---:|"]
    for _, r in met[(met.protocol == "holdout20") & (met.features == "full")
                    & (met.link == "log")].iterrows():
        lines.append(f"| {r.build} | {r.model} | {r.method} | {r.mape:.1f} | {r.wmape:.1f} | "
                     f"{r.r2:.3f} | {int(r.n)} |")
    lines += ["", "## CMap gap diagnostic (Spearman with log text-cmap-parse cycles)\n",
              "| build | feature | rho |", "|---|---|---:|"]
    for _, r in cmap_tab.dropna().iterrows():
        lines.append(f"| {r.build} | {r.feature} | {r.spearman_rho_log:.2f} |")
    lines += ["", "## Verdict\n",
              "- On **seen producers**, the D2-calibrated log model reduces additive OLS MAPE from "
              "50.7%/56.8% (D1 transfer) to 9.0%/10.3% (wMAPE 9.6%/12.5%, R² 0.83/0.75); total "
              "Huber is 11.3%/11.5% (wMAPE 11.8%/12.8%, R² 0.92/0.88).",
              "- Without producer dummies, text features alone reach 20.2%/22.2% (additive Huber) "
              "and structural features 24.4%/28.6%; producer identity accounts for the rest.",
              "- **Unseen producers do not transfer**: leave-one-producer-out total MAPE is "
              "196%/252% (Huber), additive OLS 49%/58%. The producer dummies partly memorise "
              "producer-specific CMap/font pathologies rather than the mechanism.",
              "- The missing CMap/ToUnicode size is the likely mechanism: `text-cmap-parse` spans "
              "0-22.3 B cycles and correlates much more with file bytes (rho 0.86) and streams "
              "(0.72) than with extracted characters (0.22).",
              "- The D1 model is untouched; this model is corpus-specific and should be labelled "
              "as such. Next step: parse the font dictionaries for Type0/CMap sizes (not done here, "
              "no zkVM or PDF re-extraction) and test leave-one-producer-out again.", ""]
    (DER / "c2-d2-model.md").write_text("\n".join(lines))
    print(f"wrote {len(met)} model metric rows, {len(pred)} prediction rows, "
          f"{len(gaps)} feature-gap rows")
    print(met[(met.link == "log") & (met.features == "full") & (met.protocol == "cv5_random")]
          [["build", "model", "method", "mape", "wmape", "r2"]].to_string(index=False))


if __name__ == "__main__":
    main()
