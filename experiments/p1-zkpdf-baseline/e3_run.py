#!/usr/bin/env python3
"""E3 pilot: per-phase SP1 cycle counts for zkPDF (execute-only), claims from claims.csv.

Runs `zkpdf --execute` for every document with two builds of the same zkPDF commit:
  pristine : vendor/zkpdf       (the E2 build, unpatched)
  profiler : vendor/zkpdf-e3    (commit + experiments/p1-zkpdf-baseline/profiler.patch)
Documents and their claims (page, offset, substring) come from claims.csv, which is built from
zkPDF's own extractor; `unsupported` documents (zkPDF cannot verify them) are skipped and listed.
A row is `valid_claim=1` only when that run itself shows exit code 0, substring_matches=1 and
guest_ok=1. 3 repetitions each (cycles are deterministic; the repetitions confirm that). Rows go to
results/raw/e3-pilot/e3-pilot.csv after each run (resumable). Pauses while
results/raw/e3-pilot/PAUSE exists.

Usage (after `source experiments/p1-zkpdf-baseline/env.sh`):
  .venv/bin/python experiments/p1-zkpdf-baseline/e3_run.py [--reps 3] [--builds pristine,profiler]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (  # noqa: E402
    PHASE,
    RAW,
    ZKPDF_COMMIT,
    git_commit,
    host_info,
    log,
    prover_env,
    read_rows,
    rows_for,
    run_timed,
    sha256_file,
    toolchain_versions,
    write_rows,
)

CLAIMS = HERE / "claims.csv"
REPO = HERE.parent.parent
BUILDS = {
    "pristine": HERE / "vendor" / "zkpdf" / "circuits",
    "profiler": HERE / "vendor" / "zkpdf-e3" / "circuits",
    # zkPDF-opt (mid-course review 3.1): SP1 v5 precompile patches for sha2 and rsa; the profiler
    # variant adds the same cycle-tracker markers as vendor/zkpdf-e3.
    "opt": HERE / "vendor" / "zkpdf-opt" / "circuits",
    "opt-profiler": HERE / "vendor" / "zkpdf-opt-e3" / "circuits",
}
DEFAULT_BUILDS = "pristine,profiler,opt,opt-profiler"
OUT = RAW / "e3-pilot"
CSV = OUT / "e3-pilot.csv"
SYSTEM = "zkPDF"


def inputs() -> list[dict]:
    docs = []
    for r in csv.DictReader(open(CLAIMS, newline="")):
        docs.append({
            "doc": r["doc"],
            "source": r["source"],
            "path": REPO / r["path"],
            "page": int(r["page"]) if r["page"] != "" else 0,
            "offset": int(r["offset"]) if r["offset"] != "" else 0,
            "substring": r["substring"],
            "status": r["status"],
            "note": r["note"],
        })
    return docs


def parse_stdout(stdout: str) -> tuple[dict, dict]:
    metrics, regions = {}, {}
    m = re.search(r"Number of cycles: (\d+)", stdout)
    if m:
        metrics["cycles"] = int(m.group(1))
    m = re.search(r"Substring matches: (true|false)", stdout)
    if m:
        metrics["substring_matches"] = int(m.group(1) == "true")
    m = re.search(r"Message digest hash: 0x([0-9a-f]+)", stdout)
    if m:
        metrics["guest_ok"] = int(int(m.group(1), 16) != 0)
    for name, cycles, inv in re.findall(
        r"cycle-tracker-report: (\S+) cycles=(\d+) invocations=(\d+)", stdout
    ):
        regions[name] = (int(cycles), int(inv))
    return metrics, regions


def run_one(doc: dict, build: str, rep: int, meta: dict, env: dict, elf_sha: dict) -> None:
    circuits = BUILDS[build]
    cmd = [str(circuits / "target" / "release" / "zkpdf"), "--execute",
           "--pdf-path", str(doc["path"]), "--page", str(doc["page"]), "--offset", str(doc["offset"]),
           "--substring", doc["substring"]]
    stem = OUT / "logs" / f"{doc['doc']}__{build}__rep{rep}"
    log(f"start {doc['doc']} {build} rep{rep}")
    r = run_timed(cmd, circuits / "script", env, stem)
    metrics: list[tuple[str, float, str]] = [("exit_code", r["exit_code"], "code")]
    valid = 0
    if "wall_s" in r:
        metrics += [("wall_s", r["wall_s"], "s"), ("user_s", r["user_s"], "s"), ("sys_s", r["sys_s"], "s"),
                    ("max_rss_kb", r["max_rss_kb"], "kB")]
    if r["exit_code"] == 0:
        m, regions = parse_stdout(r["stdout"])
        metrics += [(k, v, "count") for k, v in m.items()]
        for name, (cycles, inv) in sorted(regions.items()):
            metrics.append((f"region:{name}", cycles, "cycles"))
            metrics.append((f"invocations:{name}", inv, "count"))
        if "verify-total" in regions:
            unattributed = regions["verify-total"][0] - sum(
                c for n, (c, _i) in regions.items()
                if n not in ("verify-total", "io-read", "commit")
            )
            metrics.append(("verify_unattributed", unattributed, "cycles"))
        valid = int(m.get("substring_matches") == 1 and m.get("guest_ok") == 1)
    log(f"done  {doc['doc']} {build} rep{rep} exit={r['exit_code']} wall={r.get('wall_s', -1):.1f}s "
        f"valid_claim={valid} load1 {r['load_start']['loadavg1']}->{r['load_end']['loadavg1']}")
    config = {
        "build": build,
        "bytes": doc["path"].stat().st_size,
        "claim_source": "claims.csv",
        "doc": doc["doc"],
        "elf_sha256": elf_sha[build],
        "mode": "execute",
        "offset": doc["offset"],
        "page": doc["page"],
        "pdf_sha256": sha256_file(doc["path"]),
        "source": doc["source"],
        "substring": doc["substring"],
        "zkpdf_commit": ZKPDF_COMMIT,
    }
    write_rows(CSV, rows_for({**meta, "timestamp": r["timestamp"]}, config, rep, metrics,
                             {"start": r["load_start"], "end": r["load_end"]}, valid_claim=valid))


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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--builds", default=DEFAULT_BUILDS)
    ap.add_argument("--docs", default="", help="comma list; default: all docs in claims.csv")
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()

    env = prover_env()
    builds = args.builds.split(",")
    elf_sha = {}
    for b in builds:
        elf = (BUILDS[b] / "target" / "elf-compilation" / "riscv32im-succinct-zkvm-elf" / "release"
               / "zkpdf-program")
        if not (BUILDS[b] / "target" / "release" / "zkpdf").exists():
            sys.exit(f"{BUILDS[b]}: zkpdf binary missing; build first")
        elf_sha[b] = sha256_file(elf)
    docs = [d for d in inputs() if not args.docs or d["doc"] in args.docs.split(",")]
    skipped = [f"{d['doc']}: {d['note']}" for d in docs if d["status"] != "supported"]
    docs = [d for d in docs if d["status"] == "supported"]

    ok = set()
    for r in read_rows(CSV):
        if r["metric"] == "exit_code" and float(r["value"]) == 0:
            c = json.loads(r["config"])
            ok.add((c["doc"], c["build"], int(r["repetition"]), c.get("page"), c.get("offset"),
                    c.get("substring"), c.get("claim_source")))
    queue = [(d, b, rep) for d in docs for b in builds for rep in range(1, args.reps + 1)
             if (d["doc"], b, rep, d["page"], d["offset"], d["substring"], "claims.csv") not in ok]
    log(f"queue: {len(queue)} runs over {len(docs)} docs ({len(ok)} already recorded ok)")
    for d, b, rep in queue:
        log(f"  {d['doc']} {b} rep{rep}")
    for s in skipped:
        log(f"  SKIP (unsupported) {s}")
    if args.plan or not queue:
        if skipped:
            log(f"{len(skipped)} unsupported document(s) excluded")
        return

    host = host_info()
    meta = {**host, "timestamp": "", "phase": PHASE, "git_commit": git_commit(),
            "toolchain_versions": toolchain_versions(), "system": SYSTEM}
    for d, b, rep in queue:
        wait_while_paused()
        run_one(d, b, rep, meta, env, elf_sha)
    log("queue finished")


if __name__ == "__main__":
    main()
