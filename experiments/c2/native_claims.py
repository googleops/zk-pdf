#!/usr/bin/env python3
"""Pick a genuine claim for every C2 document with zkPDF's own native extractor (as P1 does).

Inputs
  data/manifests/c2-d1-sample.csv  300 stratified D1 configs (sample.py)
  data/manifests/d2.csv            D2 corpus; rows deduplicated by sha256 here

For each document:
  1. sha256 / size check against the manifest;
  2. `zkpdf-native-tools verify`   (zkPDF's `verify_pdf_signature`);
  3. `zkpdf-native-tools extract`  (zkPDF's own text extractor, per page);
  4. claim = first printable run of >=16 chars on the first page that has one, exact offset.
Documents zkPDF cannot process get a reject class and are excluded from profiling; they still
count in the E7e usability denominator.

Outputs
  data/manifests/c2-d2-docs.csv        171 unique D2 documents (one row per sha256)
  data/manifests/c2-claims.csv         every document + claim or reject class (input for c2_run)
  results/raw/c2/native-claims.jsonl   same rows as JSONL, with native stdout/stderr digests
  data/generated/c2-native/            full native stdout/stderr (git-ignored, never edited)

Usage:
  python experiments/c2/native_claims.py [--workers 8]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
P1 = Path(os.environ.get("P1_DIR", str(REPO / "experiments" / "p1-zkpdf-baseline")))
NATIVE = P1 / "native-tools" / "target" / "release" / "zkpdf-native-tools"
# Corpora are not distributed with the code release. Point ZK_DATA at the extracted
# deposit (`d1/`, `d2/`, `pki/`); D1 is resolved per config by manifest sha256.
D1_ROOTS = [Path(os.environ.get("ZK_DATA", "zk-data")) / "d1"]
D2_ROOT = Path(os.environ.get("D2_FILES", "zk-data/d2"))

D1_SAMPLE = REPO / "data" / "manifests" / "c2-d1-sample.csv"
D2_MANIFEST = REPO / "data" / "manifests" / "d2.csv"
D2_DOCS = REPO / "data" / "manifests" / "c2-d2-docs.csv"
CLAIMS = REPO / "data" / "manifests" / "c2-claims.csv"
RAW = REPO / "results" / "raw" / "c2"
RAW_JSONL = RAW / "native-claims.jsonl"
NATIVE_RAW = REPO / "data" / "generated" / "c2-native"

PRINTABLE = re.compile(r"[^\x00-\x1f\x7f]{16,}")
FALLBACK = re.compile(r"[^\x00-\x1f\x7f]{4,}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def short_error(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        if "panicked at" in ln:
            continue
        if ln.startswith("note:") or ln.startswith('thread "main"'):
            continue
        return ln[:300]
    return (lines[-1] if lines else "")[:300]


def classify_verify(out: str, err: str, code: int) -> tuple[str, str]:
    if code != 0:
        return "verify_crash", short_error(err) or out[:300]
    if "is_valid=true" in out:
        return "ok", ""
    if out.startswith("ERROR:"):
        msg = out[6:].strip()
        if "Unsupported curve" in msg:
            return "unsupported_curve", msg[:300]
        return "signature_error", msg[:300]
    if "is_valid=false" in out:
        return "signature_invalid", out[:300]
    return "verify_unknown", out[:300]


def classify_extract(out: str, err: str, code: int) -> tuple[str, str, list[str] | None]:
    if code != 0:
        msg = short_error(err)
        m = re.search(r'(ParseError\([^)]*\)|DecodeError\([^)]*\)|[A-Za-z]+Error\([^)]*\))', err)
        if m:
            msg = m.group(1)
        kind = "extract_parse" if "Parse" in msg else "extract_error"
        return kind, msg[:300], None
    try:
        pages = json.loads(out)
    except json.JSONDecodeError as e:
        return "extract_json", str(e)[:300], None
    return "ok", "", pages


def pick_claim(pages: list[str]) -> tuple[int, int, str, int]:
    """First page with >=16 printable chars; exact substring and offset in that page's text."""
    for pno, text in enumerate(pages):
        for rx in (PRINTABLE, FALLBACK):
            m = rx.search(text)
            if not m:
                continue
            sub = text[m.start():m.start() + 32]
            sub = sub.split("\n", 1)[0].rstrip()
            if len(sub) < 4:
                continue
            off = text.find(sub)
            assert off >= 0
            return pno, off, sub, len(text)
    return -1, -1, "", max((len(p) for p in pages), default=0)


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr


def one(row: dict) -> dict:
    doc_id, corpus = row["doc_id"], row["corpus"]
    path = row["path"]
    p = Path(path)
    out = {"doc_id": doc_id, "corpus": corpus, "path": path, "bytes": "", "sha256": "",
           "sha256_ok": "", "verify_exit": "", "verify": "", "verify_detail": "",
           "extract_exit": "", "extract": "", "extract_detail": "", "pages_text": "",
           "page": "", "offset": "", "substring": "", "text_chars": "",
           "status": "rejected", "reject_class": "", "reject_detail": ""}
    if not p.exists():
        out.update(status="rejected", reject_class="file_missing", reject_detail=str(p))
        return out
    digest = sha256(p)
    out.update(bytes=p.stat().st_size, sha256=digest,
               sha256_ok=int(digest == row["file_sha256"] and p.stat().st_size == int(row["file_bytes"])))
    if not out["sha256_ok"]:
        out.update(reject_class="hash_mismatch", reject_detail=row["file_sha256"])
        return out
    NATIVE_RAW.mkdir(parents=True, exist_ok=True)
    vcode, vout, verr = run([str(NATIVE), "verify", str(p)])
    (NATIVE_RAW / f"{doc_id}.verify.stdout").write_text(vout)
    (NATIVE_RAW / f"{doc_id}.verify.stderr").write_text(verr)
    vclass, vdetail = classify_verify(vout, verr, vcode)
    out.update(verify_exit=vcode, verify=vclass, verify_detail=vdetail)
    if vclass != "ok":
        out.update(reject_class=vclass, reject_detail=vdetail)
        return out
    ecode, eout, eerr = run([str(NATIVE), "extract", str(p)])
    (NATIVE_RAW / f"{doc_id}.extract.stdout").write_text(eout)
    (NATIVE_RAW / f"{doc_id}.extract.stderr").write_text(eerr)
    eclass, edetail, pages = classify_extract(eout, eerr, ecode)
    out.update(extract_exit=ecode, extract=eclass, extract_detail=edetail)
    if eclass != "ok" or pages is None:
        out.update(reject_class=eclass or "extract_error", reject_detail=edetail)
        return out
    page, off, sub, chars = pick_claim(pages)
    out.update(pages_text=len(pages), text_chars=chars, page=page, offset=off,
               substring=sub.replace("\r", " "))
    if page < 0:
        out.update(reject_class="no_text", reject_detail=f"{len(pages)} pages, no printable run")
        return out
    out["status"] = "supported"
    return out


def resolve_d1(config_id: str, digest: str) -> Path:
    first = None
    for root in D1_ROOTS:
        p = root / f"{config_id}.pdf"
        if not p.exists():
            continue
        first = first or p
        if sha256(p) == digest:
            return p
    return first or (D1_ROOTS[0] / f"{config_id}.pdf")


def d2_unique() -> list[dict]:
    rows = list(csv.DictReader(open(D2_MANIFEST, newline="")))
    seen, uniq = {}, []
    for r in rows:
        if r["sha256"] in seen:
            seen[r["sha256"]]["duplicate_rows"] += 1
            continue
        r = dict(r)
        r["duplicate_rows"] = 0
        seen[r["sha256"]] = r
        uniq.append(r)
    with open(D2_DOCS, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(uniq[0]))
        w.writeheader()
        w.writerows(uniq)
    return uniq


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    if not NATIVE.exists():
        sys.exit(f"native tools missing: {NATIVE} (build in the P1 worktree)")
    d1 = list(csv.DictReader(open(D1_SAMPLE, newline="")))
    d2 = d2_unique()
    docs = [{"doc_id": r["config_id"], "corpus": "D1",
             "path": str(resolve_d1(r["config_id"], r["file_sha256"])),
             "file_sha256": r["file_sha256"], "file_bytes": r["file_bytes"], "manifest": r}
            for r in d1]
    docs += [{"doc_id": r["doc_id"], "corpus": "D2", "path": str(D2_ROOT / f"{r['doc_id']}.pdf"),
              "file_sha256": r["sha256"], "file_bytes": r["bytes"], "manifest": r}
             for r in d2]
    print(f"{len(docs)} documents ({len(d1)} D1, {len(d2)} unique D2); D2 rows {len(d2)} unique "
          f"of {sum(1 + r['duplicate_rows'] for r in d2)}")
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(one, docs))
    CLAIMS.parent.mkdir(parents=True, exist_ok=True)
    fields = ["doc_id", "corpus", "path", "bytes", "sha256", "sha256_ok", "verify_exit",
              "verify", "verify_detail", "extract_exit", "extract", "extract_detail",
              "pages_text", "text_chars", "page", "offset", "substring", "status",
              "reject_class", "reject_detail"]
    with open(CLAIMS, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in results:
            w.writerow({k: r.get(k, "") for k in fields})
    RAW.mkdir(parents=True, exist_ok=True)
    with open(RAW_JSONL, "w") as f:
        for r in results:
            f.write(json.dumps({k: r.get(k) for k in fields}, sort_keys=True) + "\n")
    from collections import Counter
    for corpus in ("D1", "D2"):
        rs = [r for r in results if r["corpus"] == corpus]
        c = Counter(r["reject_class"] or "supported" for r in rs)
        print(f"{corpus}: {len(rs)} docs, supported {c.get('supported', 0)}, "
              f"usability {100 * c.get('supported', 0) / len(rs):.1f}%")
        for k, v in c.most_common():
            if k != "supported":
                print(f"  {k}: {v}  e.g. {next((r['reject_detail'][:120] for r in rs if r['reject_class'] == k), '')}")


if __name__ == "__main__":
    main()
