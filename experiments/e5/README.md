# E5 — differential page-1 text extraction

Task brief: `tasks/e5-differential.md`. Pins: `PINS.md`. Measurement only; `Text(S,p)` semantics
are unchanged.

Compares SPDF's `Text(S,p)` on page 1 with two reference extractors on D1 and D2:

| name | command |
|---|---|
| `spdf` | `spdf text --pdf <pdf> --page 1` (signed revision `S`) |
| `poppler` | `pdftotext -f 1 -l 1 -enc UTF-8 <pdf> -` (default reading-order/layout mode) |
| `poppler_raw` | `pdftotext -raw -f 1 -l 1 -enc UTF-8 <pdf> -` (same engine, content-stream order) |
| `mupdf` | `mutool draw -q -F txt -o - <pdf> 1` |

`poppler_raw` is the content-order control: Poppler's default mode runs a layout/table analysis
that reorders and occasionally drops characters on its own (`results/derived/e5-disagreements.md`).

## Files

- `extract_compare.py` — runs the four commands over D1 (3240 gate-(a) docs) and D2 (136
  gate-(c) in-scope docs); writes `results/raw/e5/{corpus,text-hashes,pair-metrics,diff-snippets}.csv`,
  `run-meta.json`, and raw texts for D2 + 400 D1 documents.
- `pack_raw.py` — repacks those outputs under the AGENTS.md 5 MB raw rule: every large CSV
  becomes `<name>.csv.xz` (all rows/columns kept verbatim) and the per-document texts become
  `texts.tar.xz`. `e5_io.py` lets the generators read the packed layout (it extracts the text
  archive to a temporary directory); pass `--out-dir /tmp/...` to `extract_compare.py` to test
  regeneration without touching the committed tree.
- `gen_agreement.py` — `results/derived/e5-agreement.md` (distributions, per-producer D1 rates).
- `gen_disagreements.py` — taxonomy (`results/raw/e5/classify.csv`), annotation text
  (`d2-annotations.csv`), off-page glyphs (`d2-offpage.csv`), and
  `results/derived/e5-disagreements.md` including the 5 mojibake documents.

## Run

```sh
# once: build SPDF and MuPDF (see PINS.md); MuPDF is user-space, not on PATH
cd spdf && source ../experiments/p1-zkpdf-baseline/env.sh && cargo build --release -p spdf-native && cd ..
python3 experiments/e5/extract_compare.py --jobs 8            # ~65 s on this host
python3 experiments/e5/pack_raw.py                            # 28 MB -> 1.6 MB
python3 experiments/e5/gen_agreement.py
python3 experiments/e5/gen_disagreements.py                   # ~21 s
```

Extraction is resumable (`--resume`); `--limit N` runs a smoke subset. Norm: Unicode NFC,
whitespace runs collapsed to one space; metrics are exact match, whitespace-free exact match,
token Jaccard, and normalized Levenshtein distance on both forms.
