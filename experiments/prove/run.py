#!/usr/bin/env python3
"""H4 (prove-quiet): compressed SP1 v5 proofs in a quiet window.

Implements the procedure in tasks/prove-quiet.md (Phase Q):
  - one proving job at a time, local CPU prover only (`SP1_PROVER=cpu`);
  - before each job: MemAvailable >= --min-mem-gib, 1-min loadavg < 2.0, and no other
    `omp`, `cargo`, `spdf` or `zkpdf` process (own ancestors excluded);
  - SPDF: 3 repetitions if its first repetition takes < 5 min wall, else 1;
  - zkPDF-opt: 1 repetition;
  - hard timeout: SPDF 60 min (--timeout-s), zkPDF-opt 30 min (--zkpdf-timeout-s);
  - order: all SPDF rows first (smallest document first), then zkPDF-opt;
  - every job is wrapped in `/usr/bin/time -v`; rows record wall prove_s, verify_s,
    peak RSS, proof_bytes, cycles, start/end load snapshots and the SP1-related env.

Selection CSV (produced by `experiments/prove/select.py`, or written by hand) has columns
  system,role,corpus,doc_id,sha256,bytes,size_bin3
with system in {spdf, zkpdf_opt} and role in {cell,stress,smoke}.

Raw rows: results/raw/prove/runs.csv (resumable; a row with the same
(timing_class, system, doc_id, sha256, repetition) is skipped). Per-run stdout/stderr/time
files: results/raw/prove/logs/. Scheduler waits: results/raw/prove/waits.log.

Usage (after `. experiments/p1-zkpdf-baseline/env.sh`):
  python3 experiments/prove/select.py --out results/raw/prove/selection.csv
  python3 experiments/prove/run.py --selection results/raw/prove/selection.csv
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RAW = REPO / "results" / "raw" / "prove"
LOGS = RAW / "logs"
RUNS = RAW / "runs.csv"
WAITS = RAW / "waits.log"

SPDF_BIN = REPO / "spdf" / "target" / "release" / "spdf"
SPDF_ELF = REPO / "spdf" / "elf" / "spdf-guest"
ZKPDF_CIRCUITS = HERE / "vendor" / "zkpdf-opt" / "circuits"
ZKPDF_BIN = ZKPDF_CIRCUITS / "target" / "release" / "zkpdf"
ZKPDF_ELF = ZKPDF_CIRCUITS / "target" / "elf-compilation" / "riscv32im-succinct-zkvm-elf" / "release" / "zkpdf-program"
CLAIMS = REPO / "results" / "raw" / "c2" / "native-claims.jsonl"

FIELDS = [
    "timestamp", "git_commit", "host", "cpu_model", "cores", "ram_gb", "os",
    "toolchain_versions", "system", "config", "repetition",
    "corpus", "doc_id", "sha256", "file_bytes", "role", "size_bin3", "elf_sha256",
    "status", "timing_class", "prove_s", "verify_s", "wall_s", "peak_rss_kb",
    "proof_bytes", "cycles", "concurrent_load",
]
KEY = ("timing_class", "system", "doc_id", "sha256", "repetition")
HEAVY_RE = re.compile(r"(^|/)(omp|cargo|spdf|zkpdf)([-_.0-9]|$)")


def sh(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> str:
    return subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def log(msg: str) -> None:
    print(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit() -> str:
    return sh(["git", "rev-parse", "HEAD"], cwd=REPO).strip()


def host_info() -> dict:
    total_kb = int(re.search(r"MemTotal:\s+(\d+) kB", Path("/proc/meminfo").read_text()).group(1))
    pretty = re.search(r'PRETTY_NAME="?([^"\n]+)"?', Path("/etc/os-release").read_text()).group(1)
    cpu = next((ln.split(":", 1)[1].strip() for ln in Path("/proc/cpuinfo").read_text().splitlines()
                if ln.startswith("model name")), "")
    return {"host": socket.gethostname(), "cpu_model": cpu, "cores": os.cpu_count(),
            "ram_gb": round(total_kb / 1024 / 1024),
            "os": f"{pretty}; Linux {platform.release()} {platform.machine()}"}


def toolchain_versions() -> str:
    def out(cmd: list[str]) -> str:
        p = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return p.stdout.splitlines()[0].strip() if p.stdout else "?"

    def lock_version(lock: Path, name: str) -> str:
        m = re.search(rf'name = "{re.escape(name)}"\nversion = "([^"]+)"', lock.read_text())
        return m.group(1) if m else "?"

    sp1_lock = REPO / "spdf" / "Cargo.lock"
    zk_lock = ZKPDF_CIRCUITS / "Cargo.lock"
    parts = [
        out(["cargo", "prove", "--version"]).replace(" ", "_"),
        "host-rustc=" + out(["rustc", "--version"]).replace("rustc ", ""),
        "python=" + platform.python_version(),
    ]
    for name in ("sp1-sdk", "sp1-zkvm", "sp1-prover", "sp1-core-executor"):
        parts.append(f"spdf:{name}={lock_version(sp1_lock, name)}")
    for name in ("sp1-sdk", "sp1-zkvm", "sp1-prover", "sp1-core-executor"):
        parts.append(f"zkpdf:{name}={lock_version(zk_lock, name)}")
    return ";".join(parts)


def mem_available_gib() -> float:
    m = re.search(r"MemAvailable:\s+(\d+) kB", Path("/proc/meminfo").read_text())
    return int(m.group(1)) / 1024 / 1024


def loadavg() -> tuple[float, float, float]:
    la = Path("/proc/loadavg").read_text().split()
    return float(la[0]), float(la[1]), float(la[2])


def ancestor_pids() -> set[int]:
    out, pid = set(), os.getpid()
    while pid > 1:
        out.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return out


def heavy_processes() -> list[str]:
    skip = ancestor_pids()
    heavy = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in skip:
            continue
        try:
            comm = (entry / "comm").read_text().strip()
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            ppid = int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        # Own harness: the agent's tool runners are direct children of an ancestor (the `omp`
        # session server); the `omp-python-runner-*` path also matches the `omp` pattern.
        if ppid in skip or "omp-python-runner" in cmd:
            continue
        if HEAVY_RE.search(comm) or HEAVY_RE.search(cmd):
            heavy.append(f"{pid}:{comm}:{cmd[:160]}")
    return heavy


def snapshot() -> dict:
    la = loadavg()
    return {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "mem_available_gib": round(mem_available_gib(), 2),
            "loadavg1": la[0], "loadavg5": la[1], "loadavg15": la[2],
            "heavy_processes": heavy_processes()}


def check_failures(snap: dict, min_mem_gib: float, smoke: bool = False) -> list[str]:
    fails = []
    if snap["mem_available_gib"] < min_mem_gib:
        fails.append(f"MemAvailable {snap['mem_available_gib']:.1f} GiB < {min_mem_gib:g} GiB")
    if smoke:
        return fails
    if snap["loadavg1"] >= 2.0:
        fails.append(f"loadavg1 {snap['loadavg1']:.2f} >= 2.0")
    if snap["heavy_processes"]:
        fails.append("heavy processes: " + "; ".join(snap["heavy_processes"]))
    return fails


def wait_until_quiet(min_mem_gib: float, smoke: bool = False) -> dict:
    LOGS.mkdir(parents=True, exist_ok=True)
    while True:
        snap = snapshot()
        fails = check_failures(snap, min_mem_gib, smoke)
        if not fails:
            return snap
        line = (f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} wait: "
                + " | ".join(fails) + "\n")
        with open(WAITS, "a") as f:
            f.write(line)
        log("wait: " + " | ".join(fails))
        time.sleep(60)


def wait_end_quiet(min_mem_gib: float) -> tuple[dict, float]:
    """End-of-job gate. The just-finished job itself raises the 1-min loadavg, so the loadavg
    check is evaluated after our own load has decayed (poll 60 s, at most 600 s). A foreign
    process or a memory shortfall at any poll disqualifies the row immediately."""
    end = snapshot()
    waited = 0.0
    deadline = time.monotonic() + 600.0
    while True:
        fails = check_failures(end, min_mem_gib)
        foreign = [f for f in fails if not f.startswith("loadavg1")]
        if foreign or end["loadavg1"] < 2.0 or time.monotonic() >= deadline:
            return end, waited
        line = (f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} post-job settle: "
                f"loadavg1 {end['loadavg1']:.2f} >= 2.0 (own job decaying)\n")
        with open(WAITS, "a") as f:
            f.write(line)
        log(f"post-job settle: loadavg1 {end['loadavg1']:.2f} >= 2.0 (own job decaying)")
        t0 = time.monotonic()
        time.sleep(60)
        waited += time.monotonic() - t0
        end = snapshot()


def parse_time_v(text: str) -> dict:
    def grab(pattern: str, cast=float):
        m = re.search(pattern, text)
        return cast(m.group(1)) if m else None

    def hms(s: str) -> float:
        secs = 0.0
        for part in s.split(":"):
            secs = secs * 60 + float(part)
        return secs

    wall = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (\S+)", text)
    return {"wall_s": hms(wall.group(1)) if wall else None,
            "user_s": grab(r"User time \(seconds\): (\S+)"),
            "sys_s": grab(r"System time \(seconds\): (\S+)"),
            "peak_rss_kb": grab(r"Maximum resident set size \(kbytes\): (\d+)", int)}


SP1_ENV_KEYS = [
    "SP1_PROVER", "SP1_DEV", "SP1_DEBUG", "SP1_DUMP", "SP1_FORCE_GAS",
    "SP1_ALLOW_DEPRECATED_HOOKS", "SP1_DISABLE_PROGRAM_CACHE", "SP1_CI_IN_PROGRESS",
    "SP1_GROTH16_CIRCUIT_PATH", "SP1_PLONK_CIRCUIT_PATH",
    "SHARD_SIZE", "SHARD_BATCH_SIZE", "SHARD_CHUNKING_BATCH_SIZE", "SPLIT_THRESHOLD",
    "FRI_QUERIES", "FIX_CORE_SHAPES", "FIX_RECURSION_SHAPES", "COLLECT_SHAPES",
    "SKIP_CONSTRAINTS", "SKIP_SIMULATION", "UNCONSTRAINED_CYCLE_LIMIT",
    "TRACE_FILE", "TRACE_SAMPLE_RATE", "TRACE_GEN_WORKERS",
    "CHECKPOINTS_CHANNEL_CAPACITY", "RECORDS_AND_TRACES_CHANNEL_CAPACITY",
    "PROVER_CORE_CACHE_SIZE", "RUST_LOG", "RUST_LOGGER", "RAYON_NUM_THREADS",
]


def sp1_env() -> dict:
    keep = {k: os.environ.get(k, "<unset>") for k in SP1_ENV_KEYS}
    for k, v in os.environ.items():
        if k.startswith("SP1_") and k not in keep:
            keep[k] = v
    return dict(sorted(keep.items()))


def load_claims() -> dict[str, dict]:
    claims = {}
    for line in CLAIMS.read_text().splitlines():
        if line.strip():
            j = json.loads(line)
            claims[j["sha256"]] = j
    return claims


def resolve_path(claim: dict) -> Path:
    path = Path(claim["path"])
    if not path.exists():
        raise SystemExit(f"document not found: {path}")
    got = sha256_file(path)
    if got != claim["sha256"]:
        raise SystemExit(f"sha256 mismatch for {path}: {got} != {claim['sha256']}")
    return path


def build_job(row: dict, claim: dict, path: Path) -> tuple[list[str], Path, dict]:
    system = row["system"]
    if system == "spdf":
        page = int(claim["page"]) + 1
        cmd = [
            str(SPDF_BIN), "prove",
            "--pdf", str(path),
            "--claim", "substring",
            "--text", claim["substring"],
            "--page", str(page),
            "--lint", "strict",
            "--hash-policy", "legacy-sha1",
            "--elf", str(SPDF_ELF),
        ]
        cwd = REPO / "spdf"
        cfg = {"page": page, "claim": {"kind": "substring", "text": claim["substring"]},
               "lint": "strict", "hash_policy": "legacy-sha1"}
        return cmd, cwd, cfg
    if system in ("zkpdf_opt", "zkpdf-opt"):
        cmd = [
            str(ZKPDF_BIN), "--prove", "--json",
            "--pdf-path", str(path),
            "--page", str(claim["page"]),
            "--offset", str(claim["offset"]),
            "--substring", claim["substring"],
        ]
        cfg = {"page": int(claim["page"]), "offset": int(claim["offset"]),
               "claim": {"kind": "substring", "text": claim["substring"]}}
        return cmd, ZKPDF_CIRCUITS, cfg
    raise SystemExit(f"unknown system in selection: {system}")


def elf_path_for(system: str) -> Path:
    return SPDF_ELF if system == "spdf" else ZKPDF_ELF


def existing_keys() -> set[tuple]:
    return set(existing_rows())


def existing_rows() -> dict[tuple, dict]:
    if not RUNS.exists():
        return {}
    out = {}
    with open(RUNS, newline="") as f:
        for r in csv.DictReader(f):
            out[tuple(r[k] for k in KEY)] = r
    return out


def append_row(row: dict) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    new = not RUNS.exists()
    with open(RUNS, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
        f.flush()
        os.fsync(f.fileno())


def run_one(row: dict, claim: dict, repetition: int, meta: dict, timing_class: str,
            min_mem_gib: float, timeout_s: int, zkpdf_timeout_s: int, retry_failed: bool) -> dict:
    key = (timing_class, row["system"], row["doc_id"], row["sha256"], str(repetition))
    if key in meta["done"] and not retry_failed:
        log(f"skip {key}")
        return {}
    LOGS.mkdir(parents=True, exist_ok=True)
    path = resolve_path(claim)
    job_timeout = timeout_s if row["system"] == "spdf" else zkpdf_timeout_s
    cmd, cwd, cfg = build_job(row, claim, path)
    stem = LOGS / f"{timing_class}__{row['system']}__{row['doc_id']}__rep{repetition}"
    start = wait_until_quiet(min_mem_gib, timing_class == "smoke")
    started = dt.datetime.now(dt.timezone.utc)
    log(f"start {timing_class} {row['system']} {row['doc_id']} rep{repetition}")
    env = dict(os.environ)
    env["SP1_PROVER"] = "cpu"
    for k in list(env):
        if k.startswith("SP1_NETWORK") or k in ("SP1_PRIVATE_KEY", "NETWORK_PRIVATE_KEY"):
            env.pop(k)
    with open(f"{stem}.stdout.txt", "w") as out, open(f"{stem}.stderr.txt", "w") as err:
        proc = subprocess.run(
            ["/usr/bin/time", "-v", "-o", f"{stem}.time.txt", "--",
             "/usr/bin/timeout", str(job_timeout), *cmd],
            cwd=cwd, env=env, stdout=out, stderr=err)
    end, settle_s = wait_end_quiet(min_mem_gib) if timing_class != "smoke" else (snapshot(), 0.0)
    time_txt = Path(f"{stem}.time.txt").read_text() if Path(f"{stem}.time.txt").exists() else ""
    parsed = parse_time_v(time_txt)
    stdout = Path(f"{stem}.stdout.txt").read_text(errors="replace")
    stderr = Path(f"{stem}.stderr.txt").read_text(errors="replace")
    Path(f"{stem}.load.json").write_text(json.dumps({"start": start, "end": end}, indent=1) + "\n")
    status = "ok"
    if proc.returncode == 124:
        status = "timeout"
    elif proc.returncode != 0:
        status = "error"
    result = {}
    if status == "ok":
        lines = [ln for ln in stdout.splitlines() if ln.strip().startswith("{")]
        try:
            result = json.loads(lines[-1])
        except (IndexError, json.JSONDecodeError):
            status = "error"
    if timing_class != "smoke":
        end_fails = check_failures(end, min_mem_gib)
        timing_class_row = "paper" if not check_failures(start, min_mem_gib) and not end_fails else "pilot"
        if end_fails:
            log("end check failed: " + " | ".join(end_fails))
    else:
        timing_class_row = "smoke"
    config = {
        "selection": meta["selection_name"],
        "elf": str(elf_path_for(row["system"])),
        "claim": cfg,
        "timeout_s": job_timeout,
        "settle_s": round(settle_s, 1),
        "cmd": cmd,
        "env": sp1_env(),
    }
    out_row = {
        "timestamp": started.isoformat(timespec="seconds"),
        "git_commit": meta["git"],
        "host": meta["host"]["host"],
        "cpu_model": meta["host"]["cpu_model"],
        "cores": meta["host"]["cores"],
        "ram_gb": meta["host"]["ram_gb"],
        "os": meta["host"]["os"],
        "toolchain_versions": meta["toolchain"],
        "system": row["system"],
        "config": json.dumps(config, sort_keys=True),
        "repetition": repetition,
        "corpus": row["corpus"],
        "doc_id": row["doc_id"],
        "sha256": row["sha256"],
        "file_bytes": row["bytes"],
        "role": row["role"],
        "size_bin3": row["size_bin3"],
        "elf_sha256": sha256_file(elf_path_for(row["system"])),
        "status": status,
        "timing_class": timing_class_row,
        "prove_s": result.get("prove_s", ""),
        "verify_s": result.get("verify_s", ""),
        "wall_s": parsed["wall_s"] if parsed["wall_s"] is not None else "",
        "peak_rss_kb": parsed["peak_rss_kb"] if parsed["peak_rss_kb"] is not None else "",
        "proof_bytes": result.get("proof_bytes", ""),
        "cycles": result.get("cycles", ""),
        "concurrent_load": json.dumps({"start": start, "end": end}, sort_keys=True),
    }
    if status == "timeout":
        out_row["prove_s"] = ""
        out_row["verify_s"] = ""
        out_row["proof_bytes"] = ""
    append_row(out_row)
    meta["done"].add(key)
    log(f"done {row['system']} {row['doc_id']} rep{repetition}: status={status} "
        f"prove_s={out_row['prove_s']} rss_kb={out_row['peak_rss_kb']}")
    return out_row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selection", required=True, help="selection CSV (system,role,corpus,doc_id,sha256,bytes,size_bin3)")
    ap.add_argument("--min-mem-gib", type=float, default=100.0)
    ap.add_argument("--timeout-s", type=int, default=3600, help="SPDF hard timeout (s)")
    ap.add_argument("--zkpdf-timeout-s", type=int, default=1800, help="zkPDF-opt hard timeout (s)")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--smoke", action="store_true", help="one repetition per row, timing_class=smoke")
    ap.add_argument("--max-jobs", type=int, default=0,
                    help="stop after N launched jobs (0 = unlimited); used to commit per job")
    ap.add_argument("--skip-role", action="append", default=[], metavar="ROLE",
                    help="skip selection rows whose role (split on '+') contains ROLE")
    args = ap.parse_args()

    missing = [p for p in (SPDF_BIN, SPDF_ELF, ZKPDF_BIN, ZKPDF_ELF) if not p.exists()]
    if missing:
        sys.exit("missing build artifacts: " + ", ".join(str(p) for p in missing))
    claims = load_claims()
    rows = list(csv.DictReader(open(args.selection, newline="")))
    if not rows:
        sys.exit(f"empty selection: {args.selection}")
    for r in rows:
        if r["sha256"] not in claims:
            sys.exit(f"no C2 claim for {r['doc_id']} ({r['sha256']})")
        if claims[r["sha256"]]["status"] != "supported":
            sys.exit(f"claim status for {r['doc_id']} is {claims[r['sha256']]['status']!r}, not supported")
        if not str(r.get("bytes", "")).strip():
            r["bytes"] = str(claims[r["sha256"]]["bytes"])
    spdf = sorted((r for r in rows if r["system"] == "spdf"), key=lambda r: int(r["bytes"]))
    zkpdf = sorted((r for r in rows if r["system"] in ("zkpdf_opt", "zkpdf-opt")),
                   key=lambda r: int(r["bytes"]))
    others = [r for r in rows if r["system"] not in ("spdf", "zkpdf_opt", "zkpdf-opt")]
    if others:
        sys.exit(f"unknown systems: {sorted({r['system'] for r in others})}")
    skip_roles = set(args.skip_role)
    if skip_roles:
        skipped = [r for r in rows if set(str(r.get("role", "")).split("+")) & skip_roles]
        rows = [r for r in rows if not (set(str(r.get("role", "")).split("+")) & skip_roles)]
        for r in skipped:
            log(f"skip role={r['role']}: {r['system']} {r['corpus']} {r['doc_id']}")
        spdf = [r for r in spdf if r in rows]
        zkpdf = [r for r in zkpdf if r in rows]
    meta = {"done": existing_keys(), "rows": existing_rows(), "git": git_commit(), "host": host_info(),
            "toolchain": toolchain_versions(), "selection_name": Path(args.selection).name}
    jobs_done = 0

    def limited() -> bool:
        return args.max_jobs > 0 and jobs_done >= args.max_jobs

    for row in spdf + zkpdf:
        if limited():
            break
        claim = claims[row["sha256"]]
        if args.smoke:
            out = run_one(row, claim, 0, meta, "smoke", args.min_mem_gib, args.timeout_s, args.zkpdf_timeout_s, args.retry_failed)
            jobs_done += 1 if out else 0
            continue
        if row["system"] != "spdf":
            out = run_one(row, claim, 0, meta, "paper", args.min_mem_gib, args.timeout_s, args.zkpdf_timeout_s, args.retry_failed)
            jobs_done += 1 if out else 0
            continue
        first = run_one(row, claim, 0, meta, "paper", args.min_mem_gib, args.timeout_s, args.zkpdf_timeout_s, args.retry_failed)
        jobs_done += 1 if first else 0
        wall = first.get("wall_s") if first else None
        if wall in (None, ""):
            prev = meta["rows"].get(("paper", row["system"], row["doc_id"], row["sha256"], "0"), {})
            wall = prev.get("wall_s", "")
        try:
            first_wall = float(wall)
        except (TypeError, ValueError):
            first_wall = None
        reps = 3 if first_wall is not None and first_wall < 300.0 else 1
        log(f"{row['doc_id']}: first wall_s={wall}; SPDF repetitions={reps}")
        for rep in range(1, reps):
            if limited():
                break
            out = run_one(row, claim, rep, meta, "paper", args.min_mem_gib, args.timeout_s, args.zkpdf_timeout_s, args.retry_failed)
            jobs_done += 1 if out else 0


if __name__ == "__main__":
    main()
