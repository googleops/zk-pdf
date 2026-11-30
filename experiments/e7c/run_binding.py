"""Run D3 + adaptive pdf3 claims through a candidate binding implementation.

Parses the same line-oriented harness output as experiments/e7a/run_native.py.
Modes:
  offset   -- verify_text(pdf,page,text,offset)       (zkPDF API family)
  contains -- verify_text(pdf,page,text)              (zkpdf-ziren guest API)
  coverage -- verify_pdf(pdf, approved_signer)        (ultratokenizer revision validator)
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ZK_DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
D3_MANIFEST = ROOT / "data/manifests/d3.csv"
D3_ITEMS = ZK_DATA / "d3/items"
AD_MANIFEST = ROOT / "data/manifests/d3-adaptive.csv"
AD_ITEMS = ZK_DATA / "d3-adaptive/items"

VERIFY_OK = re.compile(r"verify_and_extract=OK pages=(\d*) signature_valid=(true|false)")
VERIFY_ERR = re.compile(r"verify_and_extract=ERR (.*)")
MATCH = re.compile(r"match_offset=(\d+|NOT_FOUND)")
TEXT_OK = re.compile(r"verify_text=OK substring_matches=(true|false)")
TEXT_ERR = re.compile(r"verify_text=ERR (.*)")


def classify(sig_valid: bool, accept: bool, error: str, mode: str) -> str:
    if accept:
        return "accepted"
    low = error.lower()
    if mode == "coverage":
        if "invalidcms" in low:
            return "invalid_cms"
        if "unsignedrevision" in low or "unsign" in low:
            return "unsigned_revision"
        if "invalidbyterange" in low or "invalid_signature_gap" in low:
            return "coverage_reject"
        return "rejected"
    parse_markers = ("root object not found", "missing 'endobj'", "parseerror",
                     "text extraction error", "trailer dictionary", "unexpected eof")
    sig_markers = ("signature verification error", "not digitally signed",
                   "signature encoding", "byterange", "message digest",
                   "failed to extract signed data")
    if any(m in low for m in parse_markers):
        return "parse_failure"
    if any(m in low for m in sig_markers):
        return "signature_failure"
    if "substring_not_in_extracted_text" in low or "page_out_of_bounds" in low:
        return "text_not_extracted"
    return "other"


def parse(stdout: str) -> dict:
    out = {"signature_valid": False, "pages": 0, "t_found": False,
           "verify_text": False, "extract_ok": False,
           "error": "", "extract_error": ""}
    m = VERIFY_OK.search(stdout)
    if m:
        out["extract_ok"] = True
        out["pages"] = int(m.group(1)) if m.group(1) else 0
        out["signature_valid"] = m.group(2) == "true"
    else:
        e = VERIFY_ERR.search(stdout)
        out["extract_error"] = e.group(1) if e else "no verify_and_extract line"
    m = MATCH.search(stdout)
    if m and m.group(1) != "NOT_FOUND":
        out["t_found"] = True
    m = TEXT_OK.search(stdout)
    if m:
        out["verify_text"] = m.group(1) == "true"
    else:
        e = TEXT_ERR.search(stdout)
        if e:
            out["error"] = e.group(1)
        elif out["extract_error"]:
            out["error"] = out["extract_error"]
    return out


def task_rows(limit: int, manifest: str = "", items_root: str = "") -> list[dict]:
    sources = (
        [(Path(manifest), Path(items_root))]
        if manifest
        else [(D3_MANIFEST, D3_ITEMS), (AD_MANIFEST, AD_ITEMS)]
    )
    rows = []
    for manifest_path, items in sources:
        for m in csv.DictReader(open(manifest_path, encoding="utf-8")):
            T = m["T_genuine"] if m["variant"] == "D3-CTRL-1" else m["T_fake"]
            rows.append({"item_id": m["item_id"], "variant": m["variant"],
                         "page_index": int(m["page"]) - 1, "T": T,
                         "pdf": str(items / m["item_id"] / "pdf3.pdf")})
    return rows[:limit] if limit else rows


def run_one(args):
    row, harness, mode, fingerprint = args
    cmd = [harness, row["pdf"], "--text", row["T"], "--page", str(row["page_index"])]
    if mode == "coverage":
        cmd = [harness, row["pdf"], fingerprint]
    start = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    elapsed = (time.perf_counter() - start) * 1000.0
    parsed = parse(proc.stdout + proc.stderr)
    if mode == "coverage":
        accept = parsed["extract_ok"]
    else:
        accept = parsed["verify_text"]
    cls = classify(parsed["signature_valid"], accept,
                   parsed["error"] or parsed["extract_error"], mode)
    return {"item_id": row["item_id"], "variant": row["variant"],
            "pdf": row["pdf"], "exit_code": proc.returncode,
            "signature_valid": parsed["signature_valid"],
            "accept": accept, "reject_class": cls,
            "error": (parsed["error"] or parsed["extract_error"])[:300],
            "runtime_ms": round(elapsed, 3)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True)
    ap.add_argument("--harness", required=True)
    ap.add_argument("--mode", choices=["offset", "contains", "coverage"], required=True)
    ap.add_argument("--fingerprint", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--manifest", default="",
                    help="single manifest instead of D3 + adaptive")
    ap.add_argument("--items-root", default="",
                    help="item PDF root for --manifest")
    args = ap.parse_args()
    if bool(args.manifest) != bool(args.items_root):
        ap.error("--manifest and --items-root must be given together")
    rows = task_rows(args.limit, args.manifest, args.items_root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tasks = [(r, args.harness, args.mode, args.fingerprint) for r in rows]
    results = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_one, t) for t in tasks]
        for fut in as_completed(futures):
            results.append(fut.result())
    order = {r["item_id"]: i for i, r in enumerate(rows)}
    results.sort(key=lambda r: order[r["item_id"]])
    for r in results:
        r["system"] = args.system
    fields = ["system", "item_id", "variant", "pdf", "exit_code", "signature_valid",
              "accept", "reject_class", "error", "runtime_ms"]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(results)
    n = len(results)
    print(f"{args.system}: {sum(r['accept'] for r in results)}/{n} accept; "
          f"classes={sorted(set(r['reject_class'] for r in results))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
