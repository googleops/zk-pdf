#!/usr/bin/env python3
"""Shared I/O for the E5 artifacts: plain files when present, xz-packed otherwise.

`results/raw/e5` is kept under the AGENTS.md 5 MB raw-size rule by `pack_raw.py`:
the large per-document CSVs are stored as `<name>.csv.xz` and the per-document extracted
texts as `texts.tar.xz`. The generators read either layout, so they work on a fresh
unpacked run (plain files) and on the committed packed tree.
"""
import csv
import lzma
import tarfile
import tempfile
from pathlib import Path


def open_csv(path: Path):
    """Open a CSV for reading: plain if it exists, else its `.xz` sibling."""
    p = Path(path)
    if p.exists():
        return open(p, newline="")
    xz = p.with_name(p.name + ".xz")
    if xz.exists():
        return lzma.open(xz, "rt", newline="")
    raise FileNotFoundError(f"neither {p} nor {xz} exists; run experiments/e5/extract_compare.py")


def open_csv_write(path: Path, packed: bool = False):
    """Open a CSV for writing; `packed=True` writes `<path>.xz` (lzma, text mode)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if packed:
        return lzma.open(p.with_name(p.name + ".xz"), "wt", newline="")
    return open(p, "w", newline="")


def texts_root(raw: Path) -> Path:
    """Directory holding the per-document `<doc>__<extractor>.txt` files.

    A plain `texts/` directory wins (fresh extraction). Otherwise `texts.tar.xz` is
    extracted into a temporary directory and its `texts/` entry returned. If neither
    exists, the path to the (absent) plain directory is returned so callers can fall
    back to re-running the extractors.
    """
    raw = Path(raw)
    plain = raw / "texts"
    if plain.is_dir():
        return plain
    arch = raw / "texts.tar.xz"
    if arch.exists():
        d = Path(tempfile.mkdtemp(prefix="e5-texts-"))
        with tarfile.open(arch, "r:xz") as t:
            t.extractall(d, filter="data")
        return d / "texts"
    return plain
