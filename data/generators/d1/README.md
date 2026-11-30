# D1 generator

Deterministic, seeded generator for the D1 dataset: PAdES-signed synthetic
academic transcripts across the 3,240-config factorial grid in
`docs/02-experiment-design.md` §3.

## Factors

| Factor | Levels |
|---|---|
| `pages` | 1, 2, 4, 8, 16 |
| `producer` | `latex` (tectonic/XeTeX), `libreoffice`, `chromium` |
| `fonts` | `std14`, `subset`, `full` |
| `images` | 0, 1, 5 |
| `compression` | `none`, `flate` |
| `key` | `rsa2048-sha256`, `rsa3072-sha256`, `rsa4096-sha256`, `rsa2048-sha1` |
| `updates` | 0, 1, 3 incremental updates before signing |

## Usage

```bash
source ~/miniconda3/etc/profile.d/conda.sh && conda activate bzd-d1
export PYTHONPATH=data/generators
export BZD_DATA_ROOT=/home/andrew/zk-data   # optional; canonical shared store

python -m d1 pki                       # test root CA + issuer per RSA key size
python -m d1 generate --all --workers 16
python -m d1 generate --sample 300 --strata all
python -m d1 generate --all --resume   # skip configs already in the manifest
python -m d1 summary                   # completeness + size tables
python -m d1 verify --root /home/andrew/zk-data --workers 16  # canonical store
python -m d1 verify --workers 16       # in-worktree data/generated layout
python -m d1 groundtruth               # rebuild ground truth from the manifest
```

Outputs:

* `data/generated/d1/<config_id>.pdf` (gitignored)
* `data/manifests/d1.csv`
* `data/manifests/d1-groundtruth.jsonl`
* `results/raw/d1-generation/run-<timestamp>.json` (host/toolchain/run metadata)

## Pipeline

1. Render a fixed page sequence: page 1 has 10 course rows, later pages 16.
   HTML/Chromium, flat ODT/LibreOffice and LaTeX/tectonic share the same content
   model (`content.py`, `layout.py`).
2. Normalise fonts to the requested structural mode (`fonts.py`):
   * `subset`: producer-native embedded subset (verified, not assumed);
   * `full`: the subset font file is replaced by the full Liberation TTF;
     CID fonts get a rebuilt `CIDToGIDMap` and `/W` array;
   * `std14`: text is re-encoded to WinAnsi, font resources are replaced by
     non-embedded base-14 Type 1 fonts, and Ghostscript drops unused objects.
3. Set deterministic metadata (`/Info`, fixed dates, deterministic `/ID`) and
   apply `compression`: `none` decodes all non-image streams; `flate` compresses
   them.  Images are JPEGs (DCTDecode) in both modes.
4. Apply `updates` incremental revisions by rewriting `/Info`.
5. Sign PAdES-B-B (`/ETSI.CAdES.detached`) with pyHanko and validate with
   pyHanko against the test root.  SHA-1 signatures are accepted by an explicit
   `AcceptAllAlgorithms` validation policy; the cryptographic check is still
   performed.
6. Measure structure and append the manifest row and ground-truth record.

## Determinism

Field values, page assignment, images and fixed metadata dates derive from
`sha256(config_id)[:8]`; building the content model twice returns identical
data.  Generation is byte-deterministic: the signature dictionary `/M`, the
signature revision's `/ModDate` and both trailer `/ID` values are derived from
the config id/seed, and the test PKI is reused unchanged.  The fixed signing
time is `2025-01-02T00:00:00Z + (seed % 350 days)`.  Re-running the same
generator with the same PKI and toolchain reproduces every `file_sha256` in the
manifest.  The manifest records the hash of the exact generated file.

## Tests

```bash
PYTHONPATH=data/generators pytest -q data/generators/d1/tests
```

Tests cover content determinism, GPA/course consistency, the 3,240-config grid,
stratified sampling coverage, producer/font/compression/update factor
correctness, every key/hash combination, page count, revision count and
signature validation.

## Manifest columns

`config_id, seed, pages, producer, fonts, images, compression, key, updates,
file_sha256, file_bytes, num_objects, num_streams, num_revisions,
signed_byterange_bytes, content_stream_offset,
content_stream_compressed_bytes, content_stream_inflated_bytes,
signature_valid`

`content_stream_*` refer to the first content stream of page 1; the offset points
at the stream data (after `stream` and its EOL).

## Ground-truth schema

One JSON object per line in `data/manifests/d1-groundtruth.jsonl`:

```json
{"config_id": "...", "seed": 123, "producer": "latex", "fonts": "std14", "pages": 4,
 "fields": {"student_name": ["Jane Doe", 1], "gpa": ["3.42", 1], "...": ["...", 1]},
 "courses": [["CS0100", "Algorithms", 3, "A-", 1], "..."]}
```

* `fields`: field name -> `[value, page]`; every value is rendered on that page.
* `courses`: `[code, title, credits, grade, page]`; the row index is the list
  position.  The number of rows is `10 + 16 * (pages - 1)`.

Ground truth is rebuilt deterministically from the config IDs with
`python -m d1 groundtruth`; it does not need the PDFs.
