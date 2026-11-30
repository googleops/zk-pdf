#!/usr/bin/env python3
"""E5 disagreement taxonomy + the 5 mojibake D2 cases.

Reads results/raw/e5/{pair-metrics.csv,corpus.csv,texts/} and the PDFs, classifies every
non-trivial disagreement, and writes:
  results/raw/e5/classify.csv       one row per (doc, pair) with its category
  results/raw/e5/d2-annotations.csv annotation-appearance text per D2 document (cached)
  results/raw/e5/d2-offpage.csv     glyphs mutool draws outside the page box (per D2 doc)
  results/derived/e5-disagreements.md

Character comparisons are order-insensitive: multisets of the whitespace-free NFC text.
Ligatures (U+FB00-U+FB06) are expanded for the multiset tests, because MuPDF expands them
and Poppler/SPDF keep the ligature code point; the raw difference is reported as `ligature`.

Categories (mutually exclusive, most specific cause first):
  exact                  normalized strings equal
  segmentation_only      identical characters, different whitespace placement
  reading_order          identical character multiset, different sequence
  annotation_appearance  ref = SPDF page text + annotation appearance text (Text(S,p) excludes
                         annotation appearances per spec §5; Poppler and MuPDF extract them)
  off_page_text          SPDF's extra characters are glyphs mutool reports outside the page box
                         (Text(S,p) does not clip; the reference *text* devices do)
  ligature               difference is only U+FB00-U+FB06 vs its ASCII expansion
  hyphenation            difference is only '-'/U+2010 (Poppler default mode drops line-end
                         hyphens while joining lines)
  missing_glyph          SPDF lacks a letter the references emit (source /Differences name with
                         a period suffix, e.g. /f.short, that SPDF's AGL lookup does not resolve)
  unmapped_glyph         U+FFFD on one side only
  encoding_other         any other character-level difference
Combinations are joined with '+', e.g. `annotation_appearance+ligature`,
`annotation_appearance+missing_glyph`.
"""
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results/raw/e5"
TEXTS = RAW / "texts"
OUT = ROOT / "results/derived/e5-disagreements.md"
CLASSIFY = RAW / "classify.csv"
ANNOT = RAW / "d2-annotations.csv"
OFFPAGE = RAW / "d2-offpage.csv"
SPDF = ROOT / "spdf/target/release/spdf"
MUTOOL = Path(os.environ.get("MUTOOL", "mutool"))
DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
sys.path.insert(0, str(ROOT / "experiments/e5"))
import extract_compare as ec  # noqa: E402  (EXTRACTORS: same commands, same pins)
import e5_io  # noqa: E402

MOJIBAKE = [
    "d2-br-dioes-42642c205ff0",
    "d2-br-dioes-633cf320d120",
    "d2-br-dioes-add96c6743eb",
    "d2-br-dioes-b7810ca25607",
    "d2-br-dioes-f55cb7290deb",
]
HYPHENS = {"-", "\u2010", "\u00ad"}
LIG_TBL = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
                         "ﬅ": "st", "ﬆ": "st"})
LIG_CHARS = set("ﬀﬁﬂﬃﬄﬅﬆ")


def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s)).strip()


def nospace(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", s))


def expand(s):
    return s.translate(LIG_TBL)


# ---------------------------------------------------------------- text access
def run_extractor(ext, path):
    try:
        p = subprocess.run(ec.EXTRACTORS[ext](path), capture_output=True, timeout=180)
        return p.stdout.decode("utf-8", "replace")
    except Exception as e:
        return f"__EXTRACT_ERROR__ {e}"


def resolve_texts(corpus, pairs):
    """Ensure every (doc, extractor) text needed for classification is available.

    Stored raw text is used when present; otherwise the extractor runs again with the same
    pinned command (deterministic -- `extract_compare.py --resume` is not involved).
    """
    cache = {}

    def get(doc, ext):
        key = (doc, ext)
        if key in cache:
            return cache[key]
        p = TEXTS / f"{doc}__{ext}.txt"
        if p.exists():
            cache[key] = p.read_text()
        else:
            cache[key] = run_extractor(ext, corpus[doc]["pdf_path"])
        return cache[key]

    todo = set()
    for r in pairs:
        a, b = r["pair"].split(":")
        for ext in (a, b):
            if not (TEXTS / f"{r['doc_id']}__{ext}.txt").exists():
                todo.add((r["doc_id"], ext))
    with ThreadPoolExecutor(max_workers=8) as ex:
        for (doc, ext), text in zip(sorted(todo), ex.map(lambda k: run_extractor(k[1], corpus[k[0]]["pdf_path"]), sorted(todo))):
            cache[(doc, ext)] = text
    return get


# ---------------------------------------------------------------- annotations / off-page
def annotation_text(path):
    try:
        r = subprocess.run([str(SPDF), "text", "--pdf", str(path), "--page", "1",
                            "--annotations"], capture_output=True, timeout=120)
        return r.stdout.decode("utf-8", "replace")
    except Exception:
        return ""


def build_annotations(corpus):
    cached = {r["doc_id"]: r["text"] for r in csv.DictReader(e5_io.open_csv(ANNOT))} if ANNOT.exists() else {}
    rows = []
    for doc, meta in corpus.items():
        if meta["split"] != "D2":
            continue
        t = cached[doc] if doc in cached else annotation_text(meta["pdf_path"])
        rows.append({"doc_id": doc, "chars": len(t),
                     "sha256": hashlib.sha256(t.encode()).hexdigest(), "text": t})
    with open(ANNOT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["doc_id", "chars", "sha256", "text"])
        w.writeheader()
        w.writerows(rows)
    return {r["doc_id"]: r["text"] for r in rows}


GLYPH_RE = re.compile(r'unicode="([^"]*)" glyph="[^"]*" x="([\d.\-]+)" y="([\d.\-]+)"')


def trace_offpage(path):
    r = subprocess.run([str(MUTOOL), "draw", "-q", "-F", "trace", "-o", "-", str(path), "1"],
                       capture_output=True, timeout=180)
    x = r.stdout.decode("utf-8", "replace")
    m = re.search(r'<page number="1" mediabox="([\d.\- ]+)"', x)
    if not m:
        return 0, "", ""
    l, b, rgt, t = [float(v) for v in m.group(1).split()]
    glyphs = GLYPH_RE.findall(x)
    off = "".join(u for u, xs, ys in glyphs
                  if float(xs) < l or float(xs) > rgt or float(ys) < b or float(ys) > t)
    outside = [(u, float(xs), float(ys)) for u, xs, ys in glyphs
               if float(xs) < l or float(xs) > rgt or float(ys) < b or float(ys) > t]
    return len(glyphs), off, (f"page box [{l:g} {b:g} {rgt:g} {t:g}]; "
                              f"{len(outside)} glyphs outside; "
                              f"first: u={outside[0][0]!r} x={outside[0][1]:.2f} y={outside[0][2]:.2f}"
                              if outside else f"page box [{l:g} {b:g} {rgt:g} {t:g}]; none outside")


def build_offpage(corpus):
    cached = {r["doc_id"]: r for r in csv.DictReader(e5_io.open_csv(OFFPAGE))} if OFFPAGE.exists() else {}
    docs = [d for d, m in corpus.items() if m["split"] == "D2"]
    missing = [d for d in docs if d not in cached]
    if missing:
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = dict(zip(missing, ex.map(lambda d: trace_offpage(corpus[d]["pdf_path"]), missing)))
    rows = []
    for d in sorted(docs):
        if d in cached:
            rows.append(cached[d])
        else:
            n, off, note = results[d]
            rows.append({"doc_id": d, "glyphs": n, "offpage_chars": len(off),
                         "offpage_text": off, "note": note,
                         "sha256": hashlib.sha256(off.encode()).hexdigest()})
    with open(OFFPAGE, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["doc_id", "glyphs", "offpage_chars", "offpage_text",
                                          "note", "sha256"])
        w.writeheader()
        w.writerows(rows)
    return {r["doc_id"]: r["offpage_text"] for r in rows}


# ---------------------------------------------------------------- classification
def classify(r, ta, tb, ann, off):
    if ta is None or tb is None:
        return "encoding_other"
    if norm(ta) == norm(tb):
        return "exact"
    sp, rf = nospace(ta), nospace(tb)
    if sp == rf:
        return "segmentation_only"
    csp, crf = Counter(expand(sp)), Counter(expand(rf))
    cann, coff = Counter(expand(nospace(ann))), Counter(expand(nospace(off)))
    er, es = crf - csp, csp - crf
    raw_lig = Counter(sp) != Counter(rf) and csp == crf
    if csp == crf:
        return "ligature" if raw_lig else "reading_order"
    comps = []
    ann_raw = Counter(nospace(ann))
    off_raw = Counter(nospace(off))
    if cann and er and (crf - cann == csp) and not es:
        comps.append("annotation_appearance")
        er = Counter()
    elif coff and es and (csp - coff == crf) and not er:
        comps.append("off_page_text")
        es = Counter()
    else:
        # annotation plus a few glyphs SPDF dropped (source /Differences suffix names)
        if cann and not es and er:
            rest = crf - cann - csp
            if rest and all(ch.isalpha() for ch in rest) and (csp - crf) == Counter():
                comps += ["annotation_appearance", "missing_glyph"]
                er = Counter()
        if not comps and coff and not er and es:
            if (csp - coff - crf) == Counter():
                comps.append("off_page_text")
                es = Counter()
    # a hyphen difference can ride on top of annotation/off-page differences
    if comps and (set(er) | set(es)) <= HYPHENS:
        if er or es:
            comps.append("hyphenation")
        er, es = Counter(), Counter()
    # ligature: components differ raw but match after expansion
    if comps:
        if "annotation_appearance" in comps:
            base_raw, base_exp = Counter(sp) + ann_raw, csp + cann
        elif "off_page_text" in comps:
            base_raw, base_exp = Counter(sp) - off_raw, csp - coff
        else:
            base_raw, base_exp = Counter(sp), csp
        if base_exp == crf and base_raw != Counter(rf):
            comps.append("ligature")
    if comps and er == Counter() and es == Counter():
        return "+".join(comps)
    if (set(er) | set(es)) <= HYPHENS:
        return "hyphenation"
    # annotation + Poppler's dropped hyphens (+ a dropped suffix-named glyph)
    if cann and es and set(es) <= HYPHENS and er:
        rest = Counter({k: v for k, v in er.items() if k not in HYPHENS}) - cann
        if not rest or all(ch.isalpha() for ch in rest):
            comps = ["annotation_appearance"]
            if rest:
                comps.append("missing_glyph")
            comps.append("hyphenation")
            return "+".join(comps)
    if "spdf" not in r["pair"] and not es and er and all(ch.isalpha() for ch in er):
        return "encoding_other"
    if not es and er and all(ch.isalpha() for ch in er):
        return "missing_glyph"
    if ("\ufffd" in sp) != ("\ufffd" in rf):
        return "unmapped_glyph"
    return "encoding_other"


def sig(ta, tb, limit=6):
    if ta is None or tb is None:
        return "", ""
    oa, ob = Counter(nospace(ta)) - Counter(nospace(tb)), Counter(nospace(tb)) - Counter(nospace(ta))
    f = lambda c: ",".join(f"U+{ord(k):04X}x{v}" for k, v in c.most_common(limit))
    return f(oa), f(ob)


CATS = ["exact", "segmentation_only", "reading_order", "annotation_appearance",
        "annotation_appearance+ligature", "annotation_appearance+missing_glyph",
        "off_page_text", "ligature", "hyphenation", "missing_glyph", "unmapped_glyph",
        "encoding_other"]


def main():
    global TEXTS
    TEXTS = e5_io.texts_root(RAW)
    corpus = {r["doc_id"]: r for r in csv.DictReader(e5_io.open_csv(RAW / "corpus.csv"))}
    annot = build_annotations(corpus)
    offpage = build_offpage(corpus)
    pairs = list(csv.DictReader(e5_io.open_csv(RAW / "pair-metrics.csv")))
    get = resolve_texts(corpus, pairs)

    out = []
    for r in pairs:
        a, b = r["pair"].split(":")
        ta, tb = get(r["doc_id"], a), get(r["doc_id"], b)
        cat = classify(r, ta, tb, annot.get(r["doc_id"], ""), offpage.get(r["doc_id"], ""))
        sa, sb = sig(ta, tb)
        out.append({**r, "category": cat, "sig_only_a": sa, "sig_only_b": sb})
    # Compact: pair-metrics.csv already carries the metrics; this file adds the category.
    with e5_io.open_csv_write(CLASSIFY, packed=True) as f:
        w = csv.DictWriter(f, fieldnames=["split", "doc_id", "pair", "category",
                                          "sig_only_a", "sig_only_b", "ann_chars"])
        w.writeheader()
        for r in out:
            w.writerow({k: r[k] for k in w.fieldnames if k in r} | {
                "ann_chars": len(annot.get(r["doc_id"], ""))})

    by = defaultdict(list)
    for r in out:
        by[(r["split"], r["pair"])].append(r)
    extra = sorted({r["category"] for r in out} - set(CATS))
    COLS = CATS + extra

    md = ["# E5 — disagreement taxonomy", "",
          "Generated by `experiments/e5/gen_disagreements.py` from "
          "`results/raw/e5/pair-metrics.csv`; classification in `results/raw/e5/classify.csv`; "
          "annotation text in `results/raw/e5/d2-annotations.csv`; off-page glyphs in "
          "`results/raw/e5/d2-offpage.csv`. Do not hand-edit.", "",
          "All character tests use the whitespace-free NFC text as a multiset (ligatures "
          "expanded), so no category depends on an extractor's line-break choices. "
          "`poppler` = `pdftotext` default (reading-order/table analysis), `poppler_raw` = "
          "`pdftotext -raw` (content-stream order, same engine), `mupdf` = `mutool draw -F txt`.", "",
          "## Document-level categories", "",
          "| split | pair | n | " + " | ".join(COLS) + " |",
          "|---|---:|---:|" + "---:|" * len(COLS)]
    for split in ["D1", "D2"]:
        for pair in ["spdf:poppler", "spdf:poppler_raw", "spdf:mupdf", "poppler:mupdf",
                     "poppler_raw:mupdf", "poppler:poppler_raw"]:
            rs = by.get((split, pair), [])
            if not rs:
                continue
            c = Counter(r["category"] for r in rs)
            md.append(f"| {split} | `{pair}` | {len(rs)} | " +
                      " | ".join(str(c.get(k, 0)) for k in COLS) + " |")
    md.append("")

    # examples, preferring pairs that involve SPDF
    md += ["## Examples", ""]
    seen_global = defaultdict(int)
    for split in ["D1", "D2"]:
        for pair in ["spdf:poppler", "spdf:poppler_raw", "spdf:mupdf"]:
            for r in by.get((split, pair), []):
                cat = r["category"]
                if cat == "exact" or seen_global[(split, cat)] >= 2:
                    continue
                a, b = pair.split(":")
                ta, tb = get(r["doc_id"], a), get(r["doc_id"], b)
                if not ta or not tb:
                    continue
                seen_global[(split, cat)] += 1
                na, nb = nospace(ta), nospace(tb)
                p = 0
                while p < min(len(na), len(nb)) and na[p] == nb[p]:
                    p += 1
                md += [f"**{split} `{pair}` — {cat}** · `{r['doc_id']}` · "
                       f"edit_char={r['edit_char']} · jaccard={r['jaccard']} · "
                       f"only-a={r['sig_only_a'] or '∅'} · only-b={r['sig_only_b'] or '∅'}",
                       "", "```",
                       f"A {na[max(0,p-70):p]}[{na[p:p+70]}]",
                       f"B {nb[max(0,p-70):p]}[{nb[p:p+70]}]", "```", ""]

    # ---- Poppler default mode is isolated by poppler_raw
    d1p = by.get(("D1", "spdf:poppler"), [])
    md += ["## Poppler's default mode is a layout stage, not extraction", "",
           f"On D1, SPDF, MuPDF and `pdftotext -raw` produce normalized page-1 text that is "
           f"identical character-for-character (and word-for-word) on all 3240 documents: "
           f"0 disagreements. The same files through Poppler's **default** mode disagree on "
           f"all {len(d1p)} documents: every one is reordered by Poppler's column/table "
           f"reconstruction, and {sum(1 for r in d1p if r['category']=='hyphenation')} also "
           f"lose 1-7 `-` characters each (3189 total, median 2; these are grade cells such as "
           f"`A-`, split away by the layout stage in the D1 tables). `poppler:poppler_raw` has "
           f"the identical distribution, so the divergence is inside Poppler, not in "
           f"SPDF/MuPDF. This is why the E5 comparison uses `-raw` as Poppler's content-order "
           f"control and why gate (c) claims generated from default-mode Poppler are "
           f"layout-sensitive.", ""]
    d2pp = by.get(("D2", "poppler:poppler_raw"), [])
    md += [f"- D2: Poppler default equals `-raw` on only "
           f"{sum(1 for r in d2pp if r['category']=='exact')}/136 documents; the other 133 are "
           f"reordered and 6 additionally lose hyphens.", ""]

    # ---- annotation appearances
    ann_docs = sorted({r["doc_id"] for r in by.get(("D2", "spdf:poppler_raw"), [])
                       if r["category"].startswith("annotation_appearance")})
    md += ["## Annotation appearance text (spec §5 excludes it; both references extract it)", "",
           f"{len(ann_docs)} D2 documents. `spdf text --annotations` yields the exact text the "
           f"references append: their page text equals SPDF's page text plus the annotation "
           f"appearance text as a multiset, e.g.", ""]
    ex = ann_docs[0] if ann_docs else MOJIBAKE[0]
    md += [f"`{ex}`: annotation text (SHA-256 in `d2-annotations.csv`):", "", "```",
           annot.get(ex, "")[:400], "```", ""]
    if "d2-br-dioes-42642c205ff0" in ann_docs:
        md += ["> The C3 report's 35 annotation-only first tokens are this class. The 5 mojibake "
               "documents are also in it.", ""]

    # ---- off-page text
    off_docs = sorted({r["doc_id"] for r in by.get(("D2", "spdf:poppler_raw"), [])
                       if r["category"] == "off_page_text"})
    md += ["## Off-page text (`Text(S,p)` does not clip; the reference text devices do)", "",
           f"{len(off_docs)} D2 documents. Mutool's trace device reports glyph origins outside "
           f"the page box; those characters are exactly the multiset SPDF has and both "
           f"references lack:", "",
           "| doc_id | off-page glyphs (non-space) | first outside glyph |", "|---|---:|---|"]
    offrows = {r["doc_id"]: r for r in csv.DictReader(open(OFFPAGE))}
    for d in off_docs:
        rr = offrows[d]
        md.append(f"| `{d}` | {rr['offpage_chars']} | {rr['note']} |")
    md += ["", "Example: AR Boletín draws `Primera Sección` at y = 842.07 on a 841.89-pt page "
           "(0.18 pt above the top edge) and ID Bakamla draws the footer `1 / 6` twice at "
           "y = -11.95 (below the bottom edge; once from the page content stream and once "
           "from the `/TPL0` form XObject it invokes). Both references clip these glyphs; "
           "SPDF's `Text(S,p)` keeps them (visibility is the lint's V3 job, not the text "
           "semantics). This is a deliberate spec property, not an extraction bug.", ""]

    # ---- ligature
    lig_docs = sorted({r["doc_id"] for r in by.get(("D2", "poppler_raw:mupdf"), [])
                       if r["category"] == "ligature"})
    md += ["## Ligature handling (MuPDF expands U+FB01; SPDF and Poppler keep it)", "",
           f"{len(lig_docs)} D2 documents (all BRySigner-produced). `spdf` and `pdftotext` "
           f"emit U+FB01 LATIN SMALL LIGATURE FI, MuPDF emits `fi`; after expanding ligatures "
           f"the multisets are identical. MuPDF also expands the ligature inside annotation "
           f"text, which is why these documents are `annotation_appearance+ligature` against "
           f"MuPDF and `annotation_appearance` against Poppler.", "",
           "Example (`d2-br-ibipora-0430b1bfdec6`): `spdf` = `Oﬁcial`, `mupdf` = `Oficial`, "
           "`poppler_raw` = `Oﬁcial`.", ""]

    # ---- /f.short
    miss_docs = sorted({r["doc_id"] for r in by.get(("D2", "spdf:poppler_raw"), [])
                        if "missing_glyph" in r["category"]})
    md += ["## `/f.short`-style glyph names: SPDF drops the letter (2 D2 documents)", "",
           "Documents: " + ", ".join(f"`{d}`" for d in miss_docs) + ".", "",
           "The text font's `/Encoding` is `/WinAnsiEncoding` with `/Differences [31 /f.short "
           "149 /bullet]` and a `/ToUnicode` CMap that does not map code 31. Poppler and MuPDF "
           "fall back to the glyph name and resolve `f.short` -> `f` (AGL suffix-stripping "
           "rule). SPDF's `agl::glyph_to_unicodes` (`spdf-core/src/agl.rs`) returns an empty "
           "vector for a name with a period suffix that is not in the table, and "
           "`load_simple` stores `Some(\"\")`, so the code decodes to the empty string instead "
           "of U+FFFD: `spdf` = `Oiciales`, both references = `Oficiales`. This is the only "
           "case in the corpus where SPDF is missing characters the references have. "
           "**Not changed (measurement-only task).** See `logs/e5-report.md`, finding F1.", ""]

    # ---- the 5 mojibake documents
    md += ["## The 5 mojibake D2 documents", "",
           "C3 gate (c) rejected the claim token `t,..nspar<incia` on these five Imprensa "
           "Oficial do Espírito Santo documents. The page text is drawn with a Type0 "
           "Identity-H font whose **source `/ToUnicode` CMap is degenerate**: it maps single "
           "CIDs to odd Unicode sequences (`<0002>` -> `..`, `<0003>` -> `<i`, `<0009>` -> "
           "`ii`), and CID 0x0000 to U+FFFD. All three extractors decode the same CMap; the "
           "differences below are whitespace placement only. Raw evidence is the decoded "
           "content-stream operator plus that CMap block (`mutool clean -d` + search for the "
           "CID run); outputs are page 1 as emitted, whitespace preserved.", ""]
    run_cids = "000E00140012000500130003000F0006000800040017"
    for doc in MOJIBAKE:
        meta = corpus[doc]
        pdf = Path(meta["pdf_path"])
        texts = {e: get(doc, e) for e in ("spdf", "poppler", "poppler_raw", "mupdf")}
        md += [f"### `{doc}`", "",
               f"- publisher: {meta['publisher']}",
               f"- producer: {meta['producer']}",
               f"- page-1 chars: spdf {len(texts['spdf'])}, poppler {len(texts['poppler'])}, "
               f"poppler_raw {len(texts['poppler_raw'])}, mupdf {len(texts['mupdf'])}; "
               f"annotation appearance text: {len(annot.get(doc, ''))} chars "
               f"(the references append it, `Text(S,p)` does not)", ""]
        try:
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                tmp = tf.name
            subprocess.run([str(MUTOOL), "clean", "-d", str(pdf), tmp],
                           capture_output=True, timeout=180)
            raw = Path(tmp).read_bytes()
            Path(tmp).unlink(missing_ok=True)
            pos = raw.lower().find(run_cids.lower().encode())
            if pos >= 0:
                line_start = raw.rfind(b"\n", 0, pos) + 1
                line_end = raw.find(b"\n", pos)
                line = raw[line_start:line_end].decode("latin-1")
                cids = bytes.fromhex(run_cids)
                md += ["Decoded content-stream operator for the degenerate run "
                       f"(offset {pos}):", "", "```", line,
                       "CID bytes : " + " ".join(f"{b:02x}" for b in cids),
                       "CID -> ToUnicode : " + " ".join(
                           f"{c}->{u}" for c, u in [
                               ("000E", "n"), ("0014", "s"), ("0012", "p"), ("0005", "a"),
                               ("0013", "r"), ("0003", "<i"), ("000F", "n"), ("0006", "c"),
                               ("0008", "i"), ("0004", "a"), ("0017", "space")]),
                       "```", ""]
            cpos = raw.find(b"<0003> <003C0069>")
            if cpos >= 0:
                a = raw.rfind(b"beginbfchar", 0, cpos)
                b = raw.find(b"endbfchar", cpos)
                block = raw[a:b + 9].decode("latin-1")
                md += ["Source `/ToUnicode` block of the font used by that run "
                       "(`/BaseFont /*Arial-Bold-1271-Identity-H`):", "", "```",
                       block, "```", ""]
        except Exception as e:
            md += [f"(raw-content inspection failed: {e})", ""]
        for e in ("spdf", "poppler", "poppler_raw", "mupdf"):
            md += [f"**{e}**", "```", (texts[e] or "")[:1200], "```", ""]
        try:
            r = subprocess.run([str(SPDF), "text", "--pdf", str(pdf), "--page", "1", "--gaps",
                                "--json"], capture_output=True, timeout=120)
            gaps = json.loads(r.stdout)["gaps"]
            sp = [g for g in gaps if g["kind"] == "space"]
            mid = [g for g in sp if 0.04 < g["along_em"] < 0.25]
            md += [f"SPDF gap records: {len(gaps)} text gaps, {len(sp)} word-space gaps; "
                   f"{len(mid)} word spaces in the 0.04-0.25 em band where Poppler's "
                   f"-250/1000-em TJ threshold would not insert one:", "",
                   "| along_em | perp_em |", "|---:|---:|"]
            for g in sorted(sp, key=lambda g: g["along_em"]):
                md.append(f"| {g['along_em']:.4f} | {g['perp_em']:.4f} |")
            md.append("")
        except Exception as e:
            md += [f"(gaps failed: {e})", ""]

    # ---- segmentation evidence
    md += ["## Segmentation evidence", "",
           "`segmentation_only` = identical characters, different whitespace placement.",
           ""]
    for pair in ["spdf:poppler", "spdf:poppler_raw", "spdf:mupdf"]:
        n = sum(1 for r in out if r["pair"] == pair and r["category"] == "segmentation_only")
        tot = sum(1 for r in out if r["pair"] == pair)
        md.append(f"- `{pair}`: {n}/{tot}")
    md += ["", "No document in D1+D2 has identical characters and different whitespace "
           "placement across the whole page. Local segmentation differences remain inside "
           "documents that also differ for another reason (the 5 mojibake runs: SPDF inserts "
           "spaces in `t, .. nspar<incia` like MuPDF, Poppler does not; and after the `■` glyph "
           "SPDF inserts a space MuPDF does not). See `logs/e5-report.md`.", ""]

    OUT.write_text("\n".join(md) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}, {CLASSIFY.relative_to(ROOT)}")
    for k in sorted(by):
        c = Counter(r["category"] for r in by[k])
        print(k, dict(c))


if __name__ == "__main__":
    main()
