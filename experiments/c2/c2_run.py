#!/usr/bin/env python3
"""C2: execute-only profiled cycles for the D1 sample and D2 documents, stock and zkPDF-opt.

Builds are reused read-only from the P1 worktree:
  stock = vendor/zkpdf-e3       (zkPDF dd6f3ac + profiler.patch)
  opt   = vendor/zkpdf-opt-e3   (same + zkpdf-opt.patch: SP1 SHA-256/RSA precompiles + profiler)

Claims come from data/manifests/c2-claims.csv (native extractor, native_claims.py); only rows
with status=supported are queued. Each run records the AGENTS.md rule-2 schema in long format
(one row per metric) plus `valid_claim` (exit 0, substring_matches=1, guest_ok=1). Raw
stdout/stderr/time/load files go to results/raw/c2/logs/ and are never edited.

Cycles are load-independent; wall times are labelled pilot (rule 5). Resumable: a run whose
exit_code row already exists is skipped unless --retry-failed. `--reps 2 --docs ...` re-runs
selected documents to confirm cycle determinism.

Usage (after `. experiments/p1-zkpdf-baseline/env.sh`):
  .venv/bin/python experiments/c2/c2_run.py --workers 3
  .venv/bin/python experiments/c2/c2_run.py --reps 2 --docs id1,id2,... --workers 2
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import threading
import time
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (  # noqa: E402
    P1, PHASE, RAW, ZKPDF_COMMIT, git_commit, host_info, log, prover_env, read_rows,
    rows_for, run_timed, sha256_file, toolchain_versions, write_rows,
)

CLAIMS = HERE.parents[1] / "data" / "manifests" / "c2-claims.csv"
BUILDS = {
    "stock": P1 / "vendor" / "zkpdf-e3" / "circuits",
    "opt": P1 / "vendor" / "zkpdf-opt-e3" / "circuits",
}
OUT = RAW
CSV = OUT / "c2-runs.csv"
SYSTEM = "zkPDF"
TIMEOUT = 0
_WRITE_LOCK = threading.Lock()


def parse_stdout(stdout: str) -> tuple[dict, dict, dict]:
    metrics, regions, inv = {}, {}, {}
    m = re.search(r"Number of cycles: (\d+)", stdout)
    if m:
        metrics["cycles"] = int(m.group(1))
    m = re.search(r"Substring matches: (true|false)", stdout)
    if m:
        metrics["substring_matches"] = int(m.group(1) == "true")
    m = re.search(r"Message digest hash: 0x([0-9a-f]+)", stdout)
    if m:
        metrics["guest_ok"] = int(int(m.group(1), 16) != 0)
    for name, cycles, invocations in re.findall(
            r"cycle-tracker-report: (\S+) cycles=(\d+) invocations=(\d+)", stdout):
        regions[name] = int(cycles)
        inv[name] = int(invocations)
    return metrics, regions, inv


def failure_class(r: dict, metrics: dict) -> tuple[str, str]:
    if r["exit_code"] != 0:
        err = r["stderr"]
        m = re.search(r'(ParseError\([^)]*\)|DecodeError\([^)]*\)|[A-Za-z]+Error\([^)]*\))', err)
        if r["exit_code"] == 124:
            return "host_timeout", f"exceeded {TIMEOUT}s"
        if "panicked at" in err:
            return "host_panic", (m.group(1) if m else err.strip().splitlines()[-1][:200])
        return "host_exit", f"exit {r['exit_code']}"
    if metrics.get("substring_matches") != 1:
        return "claim_mismatch", "substring_matches=0"
    if metrics.get("guest_ok") != 1:
        return "guest_failure", "message digest hash is zero (guest returned failure output)"
    return "", ""


def run_one(doc: dict, build: str, rep: int, meta: dict, env: dict, elf_sha: dict) -> None:
    circuits = BUILDS[build]
    cmd = [str(circuits / "target" / "release" / "zkpdf"), "--execute",
           "--pdf-path", doc["path"], "--page", str(doc["page"]), "--offset", str(doc["offset"]),
           "--substring", doc["substring"]]
    if TIMEOUT:
        cmd = ["/usr/bin/timeout", str(TIMEOUT), *cmd]
    stem = OUT / "logs" / f"{doc['doc_id']}__{build}__rep{rep}"
    log(f"start {doc['doc_id']} {build} rep{rep}")
    r = run_timed(cmd, circuits / "script", env, stem)
    metrics: list[tuple[str, float, str]] = [("exit_code", r["exit_code"], "code")]
    if "wall_s" in r:
        metrics += [("wall_s", r["wall_s"], "s"), ("user_s", r["user_s"], "s"),
                    ("sys_s", r["sys_s"], "s"), ("max_rss_kb", r["max_rss_kb"], "kB")]
    parsed: dict = {}
    regions: dict = {}
    inv: dict = {}
    valid = 0
    reject_class = reject_detail = ""
    if r["exit_code"] == 0:
        parsed, regions, inv = parse_stdout(r["stdout"])
        metrics += [(k, v, "count") for k, v in parsed.items()]
        for name, cycles in sorted(regions.items()):
            metrics.append((f"region:{name}", cycles, "cycles"))
            metrics.append((f"invocations:{name}", inv[name], "count"))
        if "verify-total" in regions:
            metrics.append(("verify_unattributed", regions["verify-total"] - sum(
                c for n, c in regions.items() if n not in ("verify-total", "io-read", "commit")),
                "cycles"))
        valid = int(parsed.get("substring_matches") == 1 and parsed.get("guest_ok") == 1)
        if not valid:
            reject_class, reject_detail = failure_class(r, parsed)
    else:
        reject_class, reject_detail = failure_class(r, parsed)
    log(f"done  {doc['doc_id']} {build} rep{rep} exit={r['exit_code']} "
        f"cycles={parsed.get('cycles', -1)} wall={r.get('wall_s', -1):.2f}s valid={valid} "
        f"{reject_class} load1 {r['load_start']['loadavg1']}->{r['load_end']['loadavg1']}")
    config = {
        "build": build, "corpus": doc["corpus"], "doc_id": doc["doc_id"],
        "bytes": doc["bytes"], "elf_sha256": elf_sha[build], "mode": "execute",
        "offset": doc["offset"], "page": doc["page"], "pdf_sha256": doc["pdf_sha256"],
        "reject_class": reject_class, "reject_detail": reject_detail,
        "substring": doc["substring"], "zkpdf_commit": ZKPDF_COMMIT,
        "timeout_s": TIMEOUT,
    }
    with _WRITE_LOCK:
        write_rows(CSV, rows_for({**meta, "timestamp": r["timestamp"]}, config, rep, metrics,
                                 {"start": r["load_start"], "end": r["load_end"]}, valid_claim=valid))


def mem_available_gb() -> float:
    text = Path("/proc/meminfo").read_text()
    m = re.search(r"MemAvailable:\s+(\d+) kB", text)
    return int(m.group(1)) / 1024 / 1024 if m else 0.0


def wait_for_memory(active: int, min_gb: float, per_job_gb: float) -> None:
    need = min_gb + per_job_gb * active
    while mem_available_gb() < need:
        log(f"memory guard: MemAvailable {mem_available_gb():.1f} GiB < "
            f"{need:.1f} GiB needed for {active} running job(s); waiting")
        time.sleep(10)


def wait_while_paused() -> None:
    warned = False
    while (OUT / "PAUSE").exists():
        if not warned:
            log("PAUSE file present; waiting")
            warned = True
        time.sleep(15)
    if warned:
        log("resuming")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--builds", default="stock,opt")
    ap.add_argument("--docs", default="", help="comma list of doc_id; default all supported")
    ap.add_argument("--corpus", default="D1,D2")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8,
                    help="at most 8 (host memory rule from the orchestrator)")
    ap.add_argument("--mem-min-gb", type=float, default=16.0,
                    help="MemAvailable headroom required before launching")
    ap.add_argument("--mem-per-job-gb", type=float, default=3.0,
                    help="additional MemAvailable required per running execute job")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--out", default="c2-runs.csv", help="output CSV under results/raw/c2/")
    ap.add_argument("--timeout", type=int, default=0, help="seconds per execute run; 0 = no limit")
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()
    if args.workers > 8:
        sys.exit("refusing --workers > 8: 48 workers hit 125 GiB of RAM; orchestrator limit is 8")

    global CSV, TIMEOUT
    CSV = OUT / args.out
    TIMEOUT = args.timeout
    env = prover_env()
    builds = args.builds.split(",")
    elf_sha = {}
    for b in builds:
        elf = (BUILDS[b] / "target" / "elf-compilation" / "riscv32im-succinct-zkvm-elf" / "release"
               / "zkpdf-program")
        if not (BUILDS[b] / "target" / "release" / "zkpdf").exists():
            sys.exit(f"{BUILDS[b]}: zkpdf binary missing")
        if not (BUILDS[b] / "script").exists():
            sys.exit(f"{BUILDS[b]}/script missing (run from where the binary was built)")
        elf_sha[b] = sha256_file(elf)
        log(f"build {b}: elf {elf_sha[b]}")

    docs = []
    for r in csv.DictReader(open(CLAIMS, newline="")):
        if r["status"] != "supported" or r["corpus"] not in args.corpus.split(","):
            continue
        if args.docs and r["doc_id"] not in args.docs.split(","):
            continue
        docs.append({"doc_id": r["doc_id"], "corpus": r["corpus"], "path": r["path"],
                     "bytes": int(r["bytes"]), "pdf_sha256": r["sha256"],
                     "page": int(r["page"]), "offset": int(r["offset"]),
                     "substring": r["substring"]})
    if args.limit:
        docs = docs[:args.limit]

    done = set()
    for row in read_rows(CSV):
        if row["metric"] != "exit_code":
            continue
        c = json.loads(row["config"])
        key = (c["doc_id"], c["build"], int(row["repetition"]))
        # exit 124 is the explicit per-run execution budget: terminal, never retried
        if args.retry_failed or float(row["value"]) in (0, 124):
            done.add(key)
    queue = [(d, b, rep) for d in docs for b in builds for rep in range(1, args.reps + 1)
             if (d["doc_id"], b, rep) not in done]
    log(f"queue: {len(queue)} runs over {len(docs)} documents; {len(done)} already recorded")
    if args.plan or not queue:
        return

    host = host_info()
    meta = {**host, "timestamp": "", "phase": PHASE, "git_commit": git_commit(),
            "toolchain_versions": toolchain_versions(), "system": SYSTEM}
    log("toolchain " + meta["toolchain_versions"])
    log(f"memory at start: MemAvailable {mem_available_gb():.1f} GiB; "
        f"guard {args.mem_min_gb:.0f} + {args.mem_per_job_gb:.0f} GiB/job")
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        pending: set = set()
        for d, b, rep in queue:
            wait_while_paused()
            while len(pending) >= args.workers:
                done, pending = concurrent.futures.wait(
                    pending, return_when=concurrent.futures.FIRST_COMPLETED)
                for fut in done:
                    fut.result()
            wait_for_memory(len(pending), args.mem_min_gb, args.mem_per_job_gb)
            pending.add(ex.submit(run_one, d, b, rep, meta, env, elf_sha))
            time.sleep(0.2)
        while pending:
            done, pending = concurrent.futures.wait(
                pending, return_when=concurrent.futures.FIRST_COMPLETED)
            for fut in done:
                fut.result()
    log("queue finished")


if __name__ == "__main__":
    main()
