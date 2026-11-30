"""Pick a genuine claim (page 1) for every D2 document.

T must be a >=12-character token that appears both in Poppler's page-1 text and
in zkPDF's extracted page-1 text. Also records zkPDF signature/extraction status
and Poppler status. Read-only.
"""
from __future__ import annotations

import csv
import os
import re
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/manifests/d2.csv"
FILES = Path(os.environ.get("D2_FILES", "zk-data/d2"))
TEXT_HARNESS = ROOT / "experiments/e7e/text_harness/target/release/e7e-text-harness"
OUT = ROOT / "results/raw/e7e/d2-claims.csv"


def parse_text_harness(stdout: str) -> dict:
    out = {"signature_valid": False, "extract_ok": False, "pages": 0,
           "page0": None, "error": ""}
    m = re.search(r"signature_valid=(true|false)", stdout)
    if m:
        out["signature_valid"] = m.group(1) == "true"
    m = re.search(r"signature_error=(.*)", stdout)
    if m:
        out["error"] = m.group(1).strip()
    m = re.search(r"extract=OK pages=(\d+)", stdout)
    if m:
        out["extract_ok"] = True
        out["pages"] = int(m.group(1))
    else:
        m = re.search(r"extract=ERR (.*)", stdout)
        if m:
            out["error"] = m.group(1).strip()
    m = re.search(r"page\[0\]\.hex=([0-9a-f]*)", stdout)
    if m:
        out["page0"] = bytes.fromhex(m.group(1)).decode("utf-8", "replace")
    return out


def pick_claim(poppler: str, zkpdf: str) -> str | None:
    for token in re.findall(r"\S{12,}", poppler):
        token = token.strip()
        if len(token) >= 12 and token in zkpdf:
            return token
    for line in poppler.splitlines():
        line = line.strip()
        if len(line) >= 12 and line in zkpdf:
            return line
    return None


def worker(row: dict) -> dict:
    doc_id = row["doc_id"]
    path = FILES / f"{doc_id}.pdf"
    result = {
        "doc_id": doc_id,
        "publisher": row.get("publisher", ""),
        "country": row.get("country", ""),
        "d2_weight_publisher": row.get("d2_weight_publisher", "0"),
        "d2_weight_country": row.get("d2_weight_country", "0"),
        "pdf": str(path),
        "zk_signature_valid": False,
        "zk_pages": 0,
        "zk_extract_ok": False,
        "zk_error": "",
        "poppler_ok": False,
        "poppler_page1_bytes": 0,
        "zk_page0_bytes": 0,
        "T": "",
        "T_len": 0,
        "claim_status": "",
    }
    try:
        proc = subprocess.run([str(TEXT_HARNESS), str(path)],
                              capture_output=True, text=True, timeout=60)
        parsed = parse_text_harness(proc.stdout)
        result.update(zk_signature_valid=parsed["signature_valid"],
                      zk_pages=parsed["pages"],
                      zk_extract_ok=parsed["extract_ok"],
                      zk_error=parsed["error"][:200])
        zk_text = parsed["page0"] or ""
    except subprocess.TimeoutExpired:
        result["zk_error"] = "timeout"
        zk_text = ""
    except Exception as exc:
        result["zk_error"] = f"{type(exc).__name__}: {exc}"
        zk_text = ""

    try:
        proc = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "1", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, timeout=60,
        )
        pop_text = proc.stdout.decode("utf-8", "replace")
        result["poppler_ok"] = proc.returncode == 0
        result["poppler_page1_bytes"] = len(pop_text.encode("utf-8"))
    except subprocess.TimeoutExpired:
        result["poppler_ok"] = False
        pop_text = ""
    except Exception:
        pop_text = ""

    result["zk_page0_bytes"] = len(zk_text.encode("utf-8"))
    claim = pick_claim(pop_text, zk_text) if pop_text and zk_text else None
    if claim:
        result["T"] = claim
        result["T_len"] = len(claim)
        result["claim_status"] = "ok"
    elif not result["zk_extract_ok"]:
        result["claim_status"] = "zkpdf_extract_failed"
    elif not zk_text:
        result["claim_status"] = "zkpdf_page1_empty"
    elif not pop_text:
        result["claim_status"] = "no_poppler_text"
    else:
        result["claim_status"] = "no_common_token"
    return result


def main() -> None:
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    results = []
    with ProcessPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(worker, row) for row in rows]
        for future in as_completed(futures):
            results.append(future.result())
    order = {row["doc_id"]: index for index, row in enumerate(rows)}
    results.sort(key=lambda row: order[row["doc_id"]])
    fields = list(results[0])
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)
    ok = sum(r["claim_status"] == "ok" for r in results)
    print(f"{ok}/{len(results)} claims; status="
          f"{ {s: sum(r['claim_status'] == s for r in results) for s in set(r['claim_status'] for r in results)} }")


if __name__ == "__main__":
    main()
