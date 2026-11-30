#!/usr/bin/env python3
"""Repack results/raw/e5 under the AGENTS.md < 5 MB raw-size rule.

  * every large per-document CSV -> `<name>.csv.xz` (all rows and columns kept verbatim;
    nothing is dropped or rewritten, only compressed);
  * the per-document extracted texts -> one `texts.tar.xz` (they are highly redundant:
    ~2.6 MB of .txt -> ~0.2 MB);
  * small side files (run-meta.json, d2-annotations.csv, d2-offpage.csv) stay plain.

Idempotent: files already packed are left alone. `experiments/e5/e5_io.py` makes the
generators read the packed layout, and `extract_compare.py` recreates the plain files;
run this script afterwards to pack a fresh extraction again.

Usage: python3 experiments/e5/pack_raw.py [--check]
"""
import argparse
import lzma
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results/raw/e5"
CSVS = ["corpus.csv", "text-hashes.csv", "pair-metrics.csv", "diff-snippets.csv",
        "classify.csv"]


def xz_file(p: Path) -> int:
    out = p.with_name(p.name + ".xz")
    with open(p, "rb") as f, lzma.open(out, "wb", preset=9) as g:
        shutil.copyfileobj(f, g)
    p.unlink()
    return out.stat().st_size


def pack_texts() -> int:
    d = RAW / "texts"
    arch = RAW / "texts.tar.xz"
    if not d.is_dir():
        return arch.stat().st_size if arch.exists() else 0
    with tarfile.open(arch, "w:xz", preset=9) as t:
        t.add(d, arcname="texts")
    shutil.rmtree(d)
    return arch.stat().st_size


def total_bytes() -> int:
    return sum(p.stat().st_size for p in RAW.rglob("*") if p.is_file())


def main():
    global RAW
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report sizes, change nothing")
    ap.add_argument("--raw", default=None, help="artifact directory to pack")
    args = ap.parse_args()
    if args.raw:
        RAW = Path(args.raw)
    if not RAW.is_dir():
        raise SystemExit(f"{RAW} does not exist")
    before = total_bytes()
    print(f"before: {before} bytes ({before / 1e6:.2f} MB)")
    if args.check:
        for p in sorted(RAW.rglob("*")):
            if p.is_file():
                print(f"  {p.relative_to(RAW)} {p.stat().st_size}")
        return
    for name in CSVS:
        p = RAW / name
        if p.exists():
            n = xz_file(p)
            print(f"  packed {name} -> {name}.xz ({n} bytes)")
        elif (RAW / (name + ".xz")).exists():
            print(f"  already packed {name}.xz ({(RAW / (name + '.xz')).stat().st_size} bytes)")
    n = pack_texts()
    print(f"  texts.tar.xz {n} bytes")
    after = total_bytes()
    print(f"after: {after} bytes ({after / 1e6:.2f} MB)")
    if after >= 5_000_000:
        raise SystemExit(f"still over the 5 MB raw rule: {after} bytes")


if __name__ == "__main__":
    main()
