"""Run zkPDF's native verify_and_extract/verify_text over every D3 item.

Reads the D3 manifest and item PDFs from the D3 worktree read-only.  Writes
results/raw/e7a/zkpdf-native.csv plus per-item harness stdout.
"""
from __future__ import annotations

import argparse
import csv
import json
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
HARNESS = ROOT / "experiments/e7-poc/harness/target/release/e7-harness"
OUT = ROOT / "results/raw/e7a"
CSV_OUT = OUT / "zkpdf-native.csv"

VERIFY_OK = re.compile(r"verify_and_extract=OK pages=(\d+) signature_valid=(true|false)")
VERIFY_ERR = re.compile(r"verify_and_extract=ERR (.*)")
MATCH = re.compile(r"match_offset=(\d+|NOT_FOUND)")
TEXT_OK = re.compile(r"verify_text=OK substring_matches=(true|false) signature_valid=(true|false)")
TEXT_ERR = re.compile(r"verify_text=ERR (.*)")


def classify(accepted: bool, error: str, t_found: bool) -> str:
    if accepted:
        return "accepted"
    low = error.lower()
    parse_markers = ("root object not found", "missing 'endobj'", "parseerror",
                     "text extraction error", "trailer dictionary", "unexpected eof")
    sig_markers = ("signature verification error", "not digitally signed",
                   "signature encoding", "byterange", "message digest")
    if any(m in low for m in parse_markers):
        return "parse_failure"
    if any(m in low for m in sig_markers):
        return "signature_failure"
    if not t_found or "substring_not_in_extracted_text" in low:
        return "text_not_extracted"
    return "other"


def parse(stdout: str) -> dict:
    out = {"signature_valid": False, "pages": 0, "match_offset": None,
           "t_found": False, "verify_text": False, "error": "", "extract_error": ""}
    m = VERIFY_OK.search(stdout)
    if m:
        out["pages"] = int(m.group(1))
        out["signature_valid"] = m.group(2) == "true"
    else:
        e = VERIFY_ERR.search(stdout)
        out["extract_error"] = e.group(1) if e else "no verify_and_extract line"
    m = MATCH.search(stdout)
    if m and m.group(1) != "NOT_FOUND":
        out["match_offset"] = int(m.group(1))
        out["t_found"] = True
    m = TEXT_OK.search(stdout)
    if m:
        out["verify_text"] = m.group(1) == "true" and m.group(2) == "true"
    else:
        e = TEXT_ERR.search(stdout)
        if e:
            out["error"] = e.group(1)
        elif out["extract_error"]:
            out["error"] = out["extract_error"]
    return out


def run_one(args):
    row, pdf, tag = args
    start = time.perf_counter()
    load_start = os.getloadavg()
    proc = subprocess.run(
        [str(HARNESS), str(pdf), "--page", str(row["page_index"]), "--text", row["T"]],
        capture_output=True, text=True, timeout=300,
    )
    elapsed = (time.perf_counter() - start) * 1000.0
    load_end = os.getloadavg()
    log = OUT / "harness" / f"{row['item_id']}-{tag}.txt"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(proc.stdout + ("\n[stderr]\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
    parsed = parse(proc.stdout)
    parsed["reject_class"] = classify(parsed["verify_text"], parsed["error"] or parsed["extract_error"], parsed["t_found"])
    parsed.update(
        item_id=row["item_id"], variant=row["variant"], tag=tag,
        runtime_ms=round(elapsed, 3), exit_code=proc.returncode,
        loadavg_start=round(load_start[0], 2), loadavg_end=round(load_end[0], 2),
    )
    return parsed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--manifest", default=str(D3_MANIFEST))
    ap.add_argument("--items-root", default=str(D3_ITEMS))
    ap.add_argument("--csv", default=str(CSV_OUT))
    ap.add_argument("--summary", default=str(OUT / "native-summary.json"))
    args = ap.parse_args()
    manifest = Path(args.manifest)
    items_root = Path(args.items_root)
    out_csv = Path(args.csv)
    rows = list(csv.DictReader(open(manifest, encoding="utf-8")))
    if args.limit:
        rows = rows[: args.limit]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "harness").mkdir(exist_ok=True)
    tasks = []
    by_id = {}
    for m in rows:
        T = m["T_genuine"] if m["variant"] == "D3-CTRL-1" else m["T_fake"]
        base = {"item_id": m["item_id"], "variant": m["variant"], "T": T,
                "page_index": int(m["page"]) - 1}
        by_id[m["item_id"]] = m
        tasks.append((base, items_root / m["item_id"] / "pdf3.pdf", "pdf3"))
        tasks.append((base, items_root / m["item_id"] / "pdf2.pdf", "pdf2"))
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, t): t for t in tasks}
        for fut in as_completed(futures):
            r = fut.result()
            results.setdefault(r["item_id"], {})[r["tag"]] = r
    out_rows = []
    for item_id, m in by_id.items():
        r3 = results[item_id]["pdf3"]
        r2 = results[item_id]["pdf2"]
        claimed = m["claimed_text_rendered"] == "True"
        parts = m["base_config_id"].split("_")
        out_rows.append({
            "item_id": item_id,
            "variant": m["variant"],
            "base_config_id": m["base_config_id"],
            "producer": parts[1] if len(parts) > 1 else "",
            "compression": parts[4] if len(parts) > 4 else "",
            "pages": parts[0][1:] if parts else "",
            "page": m["page"],"page_index": int(m["page"]) - 1,
            "T": m["T_fake"] if m["variant"] != "D3-CTRL-1" else m["T_genuine"],
            "zkpdf_signature_valid": r3["signature_valid"],
            "zkpdf_error": r3["error"] or r3["extract_error"],
            "t_found_in_extraction": r3["t_found"],
            "zkpdf_verify_text": r3["verify_text"],
            "reject_class": r3["reject_class"],
            "verifier_fooled_zkpdf": bool(r3["verify_text"] and not claimed),
            "claimed_text_rendered": m["claimed_text_rendered"],
            "rendered_pdf3": m["rendered_pdf3"],
            "construction_ok": m["construction_ok"],
            "pyhanko_verdict": m["pyhanko_verdict"],
            "pyhanko_valid_pdf3": m["pyhanko_valid_pdf3"],
            "runtime_ms": r3["runtime_ms"],
            "timing_class": "pilot",
            "loadavg_start": r3["loadavg_start"],
            "loadavg_end": r3["loadavg_end"],
            "zkpdf_pages": r3["pages"],
            "zkpdf_match_offset": r3["match_offset"] if r3["match_offset"] is not None else "",
            "pdf2_zkpdf_signature_valid": r2["signature_valid"],
            "pdf2_t_found_in_extraction": r2["t_found"],
            "pdf2_zkpdf_verify_text": r2["verify_text"],
            "pdf2_reject_class": r2["reject_class"],
            "pdf2_zkpdf_error": r2["error"] or r2["extract_error"],
            "pdf2_runtime_ms": r2["runtime_ms"],
        })
    out_rows.sort(key=lambda r: r["item_id"])
    fields = list(out_rows[0])
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)
    summary = {
        "items": len(out_rows),
        "zkpdf_verify_text_accept": sum(r["zkpdf_verify_text"] for r in out_rows),
        "zkpdf_signature_valid": sum(r["zkpdf_signature_valid"] for r in out_rows),
        "verifier_fooled_zkpdf": sum(r["verifier_fooled_zkpdf"] for r in out_rows),
        "pdf2_accepted_sanity_failures": sum(r["pdf2_zkpdf_verify_text"] for r in out_rows),
        "reject_classes": {k: sum(1 for r in out_rows if r["reject_class"] == k) for k in ("accepted", "parse_failure", "signature_failure", "text_not_extracted", "other")},
        "timing_class": "pilot",
        "loadavg_start": os.getloadavg()[0],
        "loadavg_end": os.getloadavg()[0],
        "csv": str(out_csv),
    }
    Path(args.summary).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
