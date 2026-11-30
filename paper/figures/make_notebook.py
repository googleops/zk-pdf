"""Writes figures.ipynb (the notebook is the figure source; this script only lays out its cells)."""
import nbformat as nbf
C = []
md = lambda s: C.append(nbf.v4.new_markdown_cell(s))
code = lambda s: C.append(nbf.v4.new_code_cell(s))

md("""# Paper figures (Jurnal ELTIKOM)
Every figure is drawn from committed raw or derived data under `results/`. Nothing is typed in by hand.
Style follows the ELTIKOM template: Times-metric serif type (Liberation Serif, metric-compatible with
Times New Roman, which isn't installed on this host), 8–9 pt text, grayscale-safe with hatching,
600 dpi PNG plus vector PDF. Full width = 16.0 cm (A4 with 2.5 cm margins).
Run: `jupyter nbconvert --to notebook --execute --inplace paper/figures/figures.ipynb` from the repo root.""")

code(r'''import os, json, math, glob
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib as mpl, matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, FancyArrowPatch

ROOT = Path.cwd()
while not (ROOT / "AGENTS.md").exists():
    ROOT = ROOT.parent
RES, OUT = ROOT / "results", ROOT / "paper" / "figures" / "out"
OUT.mkdir(parents=True, exist_ok=True)

mpl.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Liberation Serif", "Nimbus Roman"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
    "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "lines.linewidth": 1.0, "savefig.dpi": 600, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    "pdf.fonttype": 42, "ps.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False,
})
CM = 1 / 2.54
FULL, HALF = 16.0 * CM, 7.8 * CM

def save(fig, name):
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}")
    print("wrote", OUT / f"{name}.png")''')

md("## Figure 1: what is signed vs what each verifier reads (schematic, no data)")
code(r'''fig, ax = plt.subplots(figsize=(FULL, 3.6 * CM))
ax.set_xlim(0, 100); ax.set_ylim(1.4, 10); ax.axis("off")
y, h = 5.2, 1.6
segs = [(2, 44, "0.80", "F[0:b]  (signed)"), (46, 10, "white", "/Contents\n(CMS hex)"),
        (56, 22, "0.80", "F[c:E]  (signed)"), (78, 20, "white", "")]
for x0, w, fc, lab in segs:
    ax.add_patch(Rectangle((x0, y), w, h, fc=fc, ec="black", lw=0.6,
                           hatch="////" if x0 == 78 else None))
    ax.text(x0 + w / 2, y + h / 2, lab, ha="center", va="center", fontsize=7)
for xv, lab in [(2, "0"), (46, "b"), (56, "c"), (78, "E = c+d"), (98, "|F|")]:
    ax.plot([xv, xv], [y - 0.35, y], color="black", lw=0.6)
    ax.text(xv, y - 0.9, lab, ha="center", va="top", fontsize=7, style="italic")
ax.text(88, y + h + 0.3, "appended revision\n(unsigned, after E)", ha="center", va="bottom", fontsize=7)
ax.text(1, 9.2, "Presented file F, ByteRange = [0, b, c, d]", fontsize=7.5, weight="bold")
def bracket(x0, x1, yy, text, ls="-"):
    ax.annotate("", xy=(x0, yy), xytext=(x1, yy),
                arrowprops=dict(arrowstyle="<->", lw=0.7, ls=ls, shrinkA=0, shrinkB=0))
    ax.text((x0 + x1) / 2, yy + 0.25, text, ha="center", va="bottom", fontsize=7)
bracket(2, 77.5, 7.6, "SPDF: signed revision S = F[0:E] is the only input to Text(S, p)")
bracket(2, 98, 2.1, "zkPDF: text extracted from all of F; signature checked on the first /ByteRange found by search", ls="--")
save(fig, "fig1-signed-revision")''')

md("## Figure 2: where zkVM cycles go, by file size (zkPDF-opt, execute mode)")
code(r'''bd = pd.read_csv(RES / "derived" / "c2-breakdown.csv")
bd = bd[bd.build == "opt"].copy()
bd["pct_other_all"] = bd.pct_io + bd.pct_commit + bd.pct_other
cats = [("pct_hash", "hash", "0.15", None), ("pct_rsa", "RSA", "0.45", None),
        ("pct_parse", "parse", "0.70", None), ("pct_inflate", "inflate", "white", "...."),
        ("pct_text", "text", "white", "////"), ("pct_other_all", "I/O + other", "0.92", None)]
edges = [0, 32, 128, 512, 2048, np.inf]; labels = ["<32", "32–128", "128–512", "512–2048", ">2048"]
bd["bin"] = pd.cut(bd.file_bytes / 1024, edges, labels=labels, right=False)
fig, axes = plt.subplots(1, 2, figsize=(FULL, 5.6 * CM), sharey=True, gridspec_kw={"width_ratios": [5, 3.2]})
for ax, corpus, title in zip(axes, ["D1", "D2"], ["(a) D1 synthetic transcripts", "(b) D2 real signed documents"]):
    d = bd[bd.corpus == corpus]
    rows = []
    for b in labels:
        g = d[d.bin == b]
        if len(g) == 0:
            continue
        w = g.weight.to_numpy(float)   # publisher-balanced for D2 (docs/06 §3.5), 1.0 for D1
        rows.append((b, len(g), [np.average(g[c], weights=w) for c, *_ in cats]))
    x = np.arange(len(rows)); bottom = np.zeros(len(rows))
    for j, (c, lab, fc, hatch) in enumerate(cats):
        v = np.array([r[2][j] for r in rows])
        ax.bar(x, v, 0.68, bottom=bottom, fc=fc, ec="black", lw=0.5, hatch=hatch, label=lab)
        bottom += v
    for xi, (_, n, _) in zip(x, rows):
        ax.text(xi, 101.5, f"n={n}", ha="center", va="bottom", fontsize=6.5)
    ax.set_xticks(x, [r[0] for r in rows]); ax.set_xlim(-0.6, len(rows) - 0.4); ax.set_xlabel("file size (KiB)"); ax.set_title(title, pad=10)
    ax.set_ylim(0, 108); ax.set_yticks(range(0, 101, 20))
axes[0].set_ylabel("share of cycles (%)")
axes[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), frameon=False)
save(fig, "fig2-cycle-breakdown")
summary = bd.groupby(["corpus", "bin"], observed=False).size().unstack(0); print(summary)''')

md("## Figure 3: hash + parse share vs file size, with the C2 logistic fits (stock zkPDF)")
code(r'''bd_all = pd.read_csv(RES / "derived" / "c2-breakdown.csv")
cross = pd.read_csv(RES / "derived" / "c2-h1p-crossover.csv")
fig, ax = plt.subplots(figsize=(HALF * 1.25, 5.6 * CM))
xs = np.linspace(3.5, 7.2, 200)
for corpus, mk, fc, ls in [("D1", "o", "white", "-"), ("D2", "^", "0.35", "--")]:
    d = bd_all[(bd_all.build == "stock") & (bd_all.corpus == corpus)]
    ax.scatter(d.file_bytes, d.hash_parse_pct, s=7, marker=mk, facecolors=fc, edgecolors="black",
               linewidths=0.4, label=f"{corpus} (n={len(d)})", zorder=2)
    r = cross[(cross.build == "stock") & (cross.corpus == corpus)].iloc[0]
    if corpus == "D2":   # weak fit (see c2-h1p.md): show bin medians from c2-h1p-bins.csv instead
        bins = pd.read_csv(RES / "derived" / "c2-h1p-bins.csv")
        bins = bins[(bins.build == "stock") & (bins.corpus == "D2")]
        ax.errorbar(bins.median_bytes, bins.median_hash_parse_pct,
                    yerr=[bins.median_hash_parse_pct - bins.ci_low, bins.ci_high - bins.median_hash_parse_pct],
                    fmt="s-", ms=3.5, color="black", mfc="white", lw=0.9, ls="--", capsize=1.5,
                    label="D2 bin median (95% CI)", zorder=4)
        continue
    y = r.A + (r.L - r.A) / (1 + np.exp(-r.k * (xs - r.x0)))
    ax.plot(10 ** xs, 100 * y, color="black", ls=ls, lw=0.9, label=f"{corpus} fit ($R^2$={r.r2:.2f})", zorder=3)
    if np.isfinite(r.crossover_bytes) and corpus == "D1":
        ax.axvline(r.crossover_bytes, color="0.5", lw=0.6, ls=":")
        ax.text(r.crossover_bytes * 1.08, 4, f"{r.crossover_bytes/1024:.0f} KiB", fontsize=6.5, color="0.3")
ax.axhline(60, color="0.5", lw=0.6, ls=":")
ax.set_xscale("log"); ax.set_xlabel("file size (bytes)"); ax.set_ylabel("hash + parse share of cycles (%)")
ax.set_ylim(0, 100); ax.legend(frameon=False, loc="upper left", fontsize=6.5)
save(fig, "fig3-hash-parse-vs-size")''')

md("## Figure 4: accepted items per D3 variant (60 items each) for every runnable system")
code(r'''def acc_e7a(paths):
    d = pd.concat([pd.read_csv(p) for p in paths])
    return d.assign(acc=(d.reject_class == "accepted")).groupby("variant").acc.sum()
def acc_raw(paths):
    d = pd.concat([pd.read_csv(p) for p in paths])
    return d.assign(acc=d.accept.astype(str).str.lower().eq("true")).groupby("variant").acc.sum()
R7, R7d = RES / "raw" / "e7c", RES / "raw" / "e7d"
systems = {"zkPDF (upstream)": acc_e7a([RES/"raw/e7a/zkpdf-native.csv", RES/"raw/e7a/zkpdf-native-adaptive.csv"])
                               .add(acc_raw([R7d/"zkpdf-upstream-isa1zz.csv"]), fill_value=0)}
for s, lab in [("zkpdf-initiative", "zkpdf-initiative"), ("projectzkm-zkpdf", "ProjectZKM"), ("wisk", "WISK"),
               ("kushmanmb", "kushmanmb"), ("ziren", "zkpdf-ziren (port)"), ("ultratokenizer", "ultratokenizer")]:
    systems[lab] = acc_raw([R7/f"{s}.csv", R7d/f"{s}-isa1zz.csv"])
gb = pd.read_csv(RES / "raw" / "c3" / "gate-b-d3.csv")
gb["acc"] = gb.accepted.astype(int)
systems["SPDF"] = gb[gb.lint == "off"].groupby("variant").acc.sum()
lint = gb[gb.lint == "strict"].groupby("variant").acc.sum()
variants = sorted(gb.variant.unique(), key=lambda v: (v != "D3-CTRL-1", v))
rows = list(systems) + ["SPDF + lint (strict)"]
M = np.full((len(rows), len(variants)), np.nan)
for i, s in enumerate(systems):
    for j, v in enumerate(variants):
        M[i, j] = systems[s].get(v, np.nan)
for j, v in enumerate(variants):
    if v in lint.index: M[-1, j] = lint[v]
fig, ax = plt.subplots(figsize=(FULL, 6.4 * CM))
cmap = mpl.colormaps["Greys"]
for i in range(len(rows)):
    for j, v in enumerate(variants):
        val = M[i, j]
        if np.isnan(val):
            ax.text(j, i, "–", ha="center", va="center", fontsize=6.5, color="0.5"); continue
        bad = (v != "D3-CTRL-1") and val > 0
        ax.add_patch(Rectangle((j - .5, i - .5), 1, 1, fc=cmap(0.15 + 0.7 * val / 60) if bad else "white",
                               ec="0.75", lw=0.4))
        ax.text(j, i, f"{int(val)}", ha="center", va="center", fontsize=6.5,
                color="white" if bad and val > 35 else "black", weight="bold" if bad else "normal")
ax.set_xlim(-.5, len(variants) - .5); ax.set_ylim(len(rows) - .5, -.5)
ax.set_xticks(range(len(variants)), [v.replace("D3-", "") for v in variants], rotation=60, ha="right")
ax.set_yticks(range(len(rows)), rows)
ax.axvline(0.5, color="black", lw=0.8); ax.axhline(len(systems) - 1.5, color="black", lw=0.8)
for s in ("left", "bottom"): ax.spines[s].set_visible(False)
ax.tick_params(length=0)
ax.set_title("Accepted items out of 60 per variant (shaded = false accept; CTRL = genuine control)", pad=4)
save(fig, "fig4-attack-matrix")
print(pd.DataFrame(M, index=rows, columns=variants).fillna(-1).astype(int).to_string())''')

md("## Figure 5: SPDF vs zkPDF-opt cycle ratio (H3′), per document and by size bucket")
code(r'''H3 = Path(os.environ.get("H3_DERIVED", ROOT / "results" / "derived"))
eff = pd.read_csv(H3 / "h3-efficiency.csv")
eff = eff[eff.spdf_strict.notna() & eff.zkpdf_opt.notna()].copy()
eff["r"] = eff.r_opt_strict
print("n per corpus:", eff.groupby("corpus").size().to_dict())

YT = [0.03, 0.1, 0.3, 1, 3]
YL = ["0.03", "0.1", "0.3", "1", "3"]
def ratio_lines(ax):
    ax.axhline(1.0, color="0.6", lw=0.6, ls="-")      # parity
    ax.axhline(1.10, color="black", lw=0.6, ls=":")   # acceptable band
    ax.axhline(1 / 1.3, color="black", lw=0.6, ls="--")  # 1.3x speedup

fig, axes = plt.subplots(1, 2, figsize=(FULL, 6.0 * CM), sharey=True,
                         gridspec_kw={"width_ratios": [2.5, 1.6]})
ax = axes[0]
for corpus, mk, fc in [("D1", "o", "white"), ("D2", "^", "0.6")]:
    d = eff[eff.corpus == corpus]
    ax.scatter(d.file_bytes, d.r, s=7, marker=mk, facecolors=fc, edgecolors="black",
               linewidths=0.4, label=f"{corpus} (n={len(d)})", zorder=3)
ratio_lines(ax)
ax.axvline(250_000, color="0.5", lw=0.6, ls=":")
ax.set_xscale("log"); ax.set_yscale("log")
ax.set_yticks(YT); ax.set_yticklabels(YL); ax.yaxis.set_minor_locator(mpl.ticker.NullLocator())
ax.set_ylim(0.03, 3)
x0 = next(t for t in ax.get_xticks() if t >= ax.get_xlim()[0])   # first visible x tick
ax.text(x0, 1.10, "1.10", ha="left", va="bottom", fontsize=6.5, color="0.3")
ax.text(x0, 1 / 1.3, "1/1.3", ha="left", va="bottom", fontsize=6.5, color="0.3")
ax.set_xlabel("file size (bytes)"); ax.set_ylabel("SPDF / zkPDF-opt cycles")
ax.set_title("(a) cycle ratio per document")
ax.legend(frameon=False, loc="lower left")

ax = axes[1]
B3 = [("<10 KB", "<10 KB"), ("10-250 KB", "10–250 KB"), (">=250 KB", "≥250 KB")]
for i, (key, _lab) in enumerate(B3):
    for corpus, off, fc in [("D1", -0.18, "white"), ("D2", 0.18, "0.6")]:
        v = eff[(eff.corpus == corpus) & (eff.size_bin3 == key)].r.dropna().to_numpy()
        if len(v) == 0:      # empty group: no box, no label
            continue
        pos = i + off
        ax.boxplot([v], positions=[pos], widths=0.32, whis=(10, 90), showfliers=False,
                   patch_artist=True,
                   boxprops=dict(facecolor=fc, edgecolor="black", lw=0.6),
                   medianprops=dict(color="black", lw=1.0),
                   whiskerprops=dict(color="black", lw=0.6),
                   capprops=dict(color="black", lw=0.6))
        ax.text(pos, 0.035 if corpus == "D1" else 0.047, f"n={len(v)}", ha="center",
                va="bottom", fontsize=6.5)
ratio_lines(ax)
ax.set_xticks(range(len(B3)), [lab for _key, lab in B3])
ax.set_xlim(-0.55, len(B3) - 0.45)
ax.set_yscale("log")
ax.set_yticks(YT); ax.set_yticklabels(YL); ax.yaxis.set_minor_locator(mpl.ticker.NullLocator())
ax.set_ylim(0.03, 3)
ax.set_title("(b) by size bucket")
save(fig, "fig5-spdf-vs-zkpdf")''')

md("## Figure 6: where SPDF cycles go, by file size (SPDF strict, profiling build)")
code(r'''H3 = Path(os.environ.get("H3_DERIVED", ROOT / "results" / "derived"))
eff = pd.read_csv(H3 / "h3-efficiency.csv")
eff = eff[eff.spdf_strict.notna() & eff.zkpdf_opt.notna()]
reg = pd.read_csv(H3 / "h3-regions.csv")
d = reg.merge(eff[["corpus", "doc_id", "file_bytes", "weight_publisher", "size_bin5"]],
              on=["corpus", "doc_id"], how="inner")
print("n per corpus:", d.groupby("corpus").size().to_dict())

d["cms_other"] = d.cms - d.cms_digest - d.cms_rsa
d["structure"] = d.sig_derive + d.xref_build + d.reach + d.page_load
d["lint_claim"] = d.lint + d.claim
cats = [("cms_digest", "hash", "0.15", None), ("cms_rsa", "RSA", "0.45", None),
        ("cms_other", "CMS other", "white", "xxx"), ("structure", "structure", "0.70", None),
        ("text", "text", "white", "////"), ("lint_claim", "lint + claim", "white", "...."),
        ("other", "I/O + other", "0.92", None)]
sh = d[[c for c, *_ in cats]].div(d.total, axis=0) * 100   # per-document shares (%)
dev = (sh.sum(axis=1) - 100).abs()
viol = d.loc[dev > 0.01, ["corpus", "doc_id", "total"]]
if len(viol):
    print(f"share-sum violators (|sum-100| > 0.01 pp): {len(viol)}")
    print(viol.assign(share_sum=sh.sum(axis=1)[dev > 0.01]).to_string(index=False))
assert len(viol) == 0, f"{len(viol)} documents' shares do not sum to 100 +/- 0.01"
print(f"all {len(d)} documents sum to 100 +/- 0.01 pp (max |dev| = {dev.max():.2e})")

B5 = [("<32 KiB", "<32"), ("32-128 KiB", "32–128"), ("128-512 KiB", "128–512"),
      ("512-2048 KiB", "512–2048"), (">=2048 KiB", ">2048")]
fig, axes = plt.subplots(1, 2, figsize=(FULL, 5.6 * CM), sharey=True,
                         gridspec_kw={"width_ratios": [5, 3.2]})
for ax, corpus, title in zip(axes, ["D1", "D2"],
                             ["(a) D1 synthetic transcripts", "(b) D2 real signed documents"]):
    g = d[d.corpus == corpus]
    rows = []
    for key, lab in B5:
        s = g[g.size_bin5 == key]
        if len(s) == 0:      # empty bin omitted, as in Fig 2
            continue
        w = s.weight_publisher.to_numpy(float) if corpus == "D2" else np.ones(len(s))
        rows.append((lab, len(s), [np.average(sh.loc[s.index, c], weights=w) for c, *_ in cats]))
    x = np.arange(len(rows)); bottom = np.zeros(len(rows))
    for j, (c, lab, fc, hatch) in enumerate(cats):
        v = np.array([r[2][j] for r in rows])
        ax.bar(x, v, 0.68, bottom=bottom, fc=fc, ec="black", lw=0.5, hatch=hatch, label=lab)
        bottom += v
    for xi, (_, n, _) in zip(x, rows):
        ax.text(xi, 101.5, f"n={n}", ha="center", va="bottom", fontsize=6.5)
    ax.set_xticks(x, [r[0] for r in rows]); ax.set_xlim(-0.6, len(rows) - 0.4)
    ax.set_xlabel("file size (KiB)"); ax.set_title(title, pad=10)
    ax.set_ylim(0, 108); ax.set_yticks(range(0, 101, 20))
axes[0].set_ylabel("share of cycles (%)")
axes[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), frameon=False)
save(fig, "fig6-spdf-breakdown")''')

nb = nbf.v4.new_notebook(); nb.cells = C
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nbf.write(nb, "paper/figures/figures.ipynb")
print("ok")
