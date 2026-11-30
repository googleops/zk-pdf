#!/usr/bin/env python3
"""Build experiments/p1-zkpdf-baseline/claims.csv: the claim (page, offset, substring) used for
every measured document, taken from zkPDF's *own* extractor (the code the guest runs, built for the
host in native-tools/), never guessed.

A claim is valid only if
  - zkPDF's native signature verification accepts the file, and
  - the substring occurs in the extracted text of that page at that offset.
Runs with a claim that does not satisfy this (or where the guest rejects the document) are flagged
`valid_claim=0` in the raw CSVs and excluded from derived tables.

Inputs: the 6 sample PDFs zkPDF ships with, plus every row of the pilot manifest
(data/manifests/e3-pilot-zkpdf-pdfs.csv).

Usage: .venv/bin/python experiments/p1-zkpdf-baseline/e3_claims.py
"""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = HERE / "claims.csv"
SAMPLES = HERE / "vendor" / "zkpdf" / "pdf-utils" / "sample-pdfs"
MANIFEST = REPO / "data" / "manifests" / "e3-pilot-zkpdf-pdfs.csv"
NATIVE = HERE / "native-tools" / "target" / "release" / "zkpdf-native-tools"
SAMPLE_DOCS = ["digitally_signed", "GST-certificate", "pades_signed",
               "ecdsa256_signed", "ecdsa384_signed", "ecdsa512_signed"]


def native(*args: str) -> str:
    return subprocess.run([str(NATIVE), *args], capture_output=True, text=True).stdout.strip()


def pick_claim(pdf: Path) -> tuple[int, int, str, str]:
    """(page, offset, substring, note) for the first usable text line of page 0."""
    import json

    pages = json.loads(native("extract", str(pdf)))
    if not pages:
        return 0, 0, "", "no pages"
    text = pages[0]
    for line in text.split("\n"):
        if len(line) >= 8:
            return 0, text.index(line), line, ""
    for line in text.split("\n"):
        if line:
            return 0, text.index(line), line, "short substring"
    return 0, 0, "", "page 0 has no text"


def main() -> None:
    if not NATIVE.exists():
        sys.exit(f"{NATIVE} missing; build native-tools first")
    rows = []
    docs = [{"doc": d, "source": "zkpdf-sample", "path": SAMPLES / f"{d}.pdf"} for d in SAMPLE_DOCS]
    for r in csv.DictReader(open(MANIFEST, newline="")):
        docs.append({"doc": r["id"], "source": "e3-pilot", "path": REPO / r["path"]})
    for d in docs:
        pdf = d["path"]
        if not pdf.exists():
            sys.exit(f"missing {pdf}")
        ver = native("verify", str(pdf))
        row = {"doc": d["doc"], "source": d["source"], "path": str(pdf.relative_to(REPO)),
               "bytes": pdf.stat().st_size, "native_verify": ver.split(" ")[0]}
        if ver.startswith("ERROR"):
            row.update({"page": "", "offset": "", "substring": "", "status": "unsupported",
                        "note": ver})
        else:
            page, off, sub, note = pick_claim(pdf)
            row.update({"page": page, "offset": off, "substring": sub,
                        "status": "supported" if sub else "no-text", "note": note})
        rows.append(row)
        print(f"{row['doc']:18s} {row['status']:11s} page={row['page']} offset={row['offset']} "
              f"substring={row['substring'][:60]!r} {row['note'][:60]}")

    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {OUT.relative_to(REPO)} ({len(rows)} docs, "
          f"{sum(r['status'] != 'supported' for r in rows)} unsupported/no-text)")


if __name__ == "__main__":
    main()
