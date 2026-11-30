"""Run every runnable system on genuine D2 claims (usability baseline)."""
from __future__ import annotations

import csv
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/e7c"))
from run_binding import classify, parse  # noqa: E402

CLAIMS = ROOT / "results/raw/e7e/d2-claims.csv"
OUT_DIR = ROOT / "results/raw/e7e"
FINGERPRINT = "cef57be1a0783e1f3fe740f49448a488d871ea4f0d6f906cbff9cae676c056bb"

SYSTEMS = {
    "zkpdf-upstream": ("experiments/e7-poc/harness/target/release/e7-harness", "offset"),
    "zkpdf-initiative": ("experiments/e7c/build/zkpdf-initiative/target/release/e7c-zkpdf-initiative-harness", "offset"),
    "projectzkm-zkpdf": ("experiments/e7c/build/projectzkm-zkpdf/target/release/e7c-projectzkm-zkpdf-harness", "offset"),
    "wisk": ("experiments/e7c/build/wisk/target/release/e7c-wisk-harness", "offset"),
    "kushmanmb": ("experiments/e7c/build/kushmanmb/target/release/e7c-kushmanmb-harness", "offset"),
    "ziren": ("experiments/e7c/harness-ziren/target/release/e7c-ziren-harness", "contains"),
    "ultratokenizer": ("experiments/e7c/harness-coverage/target/release/e7c-coverage-harness", "coverage"),
}


def run_one(task: tuple[str, dict, str, str, str]) -> dict:
    system, row, harness, mode, fingerprint = task
    timeout = False
    start = time.perf_counter()
    if mode == "coverage":
        cmd = [harness, row["pdf"], fingerprint]
    else:
        cmd = [harness, row["pdf"], "--text", row["T"], "--page", "0"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        stdout, code = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired:
        timeout = True
        stdout, code = "", None
    elapsed = (time.perf_counter() - start) * 1000.0
    parsed = parse(stdout)
    accept = parsed["extract_ok"] if mode == "coverage" else parsed["verify_text"]
    cls = ("timeout" if timeout else
           classify(parsed["signature_valid"], accept,
                    parsed["error"] or parsed["extract_error"], mode))
    return {
        "system": system, "doc_id": row["doc_id"], "T": row["T"], "page": 1,
        "pdf": row["pdf"], "exit_code": code,
        "signature_valid": parsed["signature_valid"], "accept": accept,
        "t_found": parsed["t_found"], "reject_class": cls,
        "error": (parsed["error"] or parsed["extract_error"])[:300],
        "runtime_ms": round(elapsed, 3), "timeout": timeout,
    }


def main() -> None:
    claims = {r["doc_id"]: r for r in csv.DictReader(open(CLAIMS, encoding="utf-8"))}
    for system, (harness, mode) in SYSTEMS.items():
        if system == "ultratokenizer":
            rows = list(claims.values())
        else:
            rows = [r for r in claims.values() if r["claim_status"] == "ok"]
        tasks = [(system, r, str(ROOT / harness), mode,
                  FINGERPRINT if mode == "coverage" else "") for r in rows]
        results = []
        with ProcessPoolExecutor(max_workers=16) as pool:
            futures = [pool.submit(run_one, task) for task in tasks]
            for future in as_completed(futures):
                results.append(future.result())
        order = {r["doc_id"]: index for index, r in enumerate(rows)}
        results.sort(key=lambda r: order[r["doc_id"]])
        out = OUT_DIR / f"{system}-d2.csv"
        with open(out, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(results[0]))
            writer.writeheader()
            writer.writerows(results)
        accepted = sum(r["accept"] for r in results)
        timeouts = sum(r["timeout"] for r in results)
        print(f"{system}: {accepted}/{len(results)} accept, {timeouts} timeouts")


if __name__ == "__main__":
    main()
