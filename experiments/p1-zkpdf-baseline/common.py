"""Shared helpers for the P1 measurement scripts (E2 reproduction, E3 pilot profiler).

Every raw CSV written by these scripts uses the AGENTS.md rule-2 schema plus the two columns of
rule 5 (timing integrity), long format, one row per (system, config, repetition, metric):

    timestamp, git_commit, host, cpu_model, cores, ram_gb, os, toolchain_versions,
    system, config, repetition, metric, value, unit, phase, concurrent_load

`phase` is "pilot" for timings taken on this shared host (AGENTS.md rule 5); `concurrent_load`
is JSON with the 1/5/15-min loadavg and the other heavy processes (>= 5 % CPU, lifetime average)
at the start and at the end of the run. Cycle counts do not depend on it.

Raw outputs (stdout/stderr, GNU time reports, load snapshots) are stored next to the CSV and
never edited.
"""
from __future__ import annotations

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
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RAW = REPO / "results" / "raw"

SCHEMA = [
    "timestamp",
    "git_commit",
    "host",
    "cpu_model",
    "cores",
    "ram_gb",
    "os",
    "toolchain_versions",
    "system",
    "config",
    "repetition",
    "metric",
    "value",
    "unit",
    "phase",
    "concurrent_load",
    "valid_claim",
]
HEAVY_CPU_PCT = 5.0
PHASE = "pilot"

ZKPDF_COMMIT = "dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18"


def sh(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> str:
    """Run a command, return stdout (raises on failure)."""
    return subprocess.run(
        cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout


def git_commit() -> str:
    return sh(["git", "rev-parse", "HEAD"], cwd=REPO).strip()


def host_info() -> dict:
    meminfo = Path("/proc/meminfo").read_text()
    total_kb = int(re.search(r"MemTotal:\s+(\d+) kB", meminfo).group(1))
    os_release = Path("/etc/os-release").read_text()
    pretty = re.search(r'PRETTY_NAME="?([^"\n]+)"?', os_release).group(1)
    cpu = ""
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    return {
        "host": socket.gethostname(),
        "cpu_model": cpu,
        "cores": os.cpu_count(),
        "ram_gb": round(total_kb / 1024 / 1024),  # MemTotal in GiB, rounded
        "os": f"{pretty}; Linux {platform.release()} {platform.machine()}",
    }


def toolchain_versions() -> str:
    """Exact versions of the tools that produced the binaries under test."""
    cargo_prove = sh(["cargo", "prove", "--version"]).strip()  # e.g. cargo-prove sp1 (38f0f14 ...)
    zkvm_rustc = subprocess.run(
        ["rustc", "+succinct", "--version"], capture_output=True, text=True, check=False
    ).stdout.split("\n")[0].replace("rustc ", "")
    host_rustc = subprocess.run(
        ["rustc", "+1.87.0", "--version"], capture_output=True, text=True, check=False
    ).stdout.split("\n")[0].replace("rustc ", "")
    go = sh(["go", "version"]).strip().replace("go version ", "")
    gcc = sh(["x86_64-conda-linux-gnu-gcc", "-dumpfullversion"]).strip()
    lock = (HERE / "vendor" / "zkpdf" / "circuits" / "Cargo.lock").read_text()
    sp1 = {}
    for name in ("sp1-sdk", "sp1-zkvm", "sp1-prover", "sp1-core-executor"):
        m = re.search(rf'name = "{re.escape(name)}"\nversion = "([^"]+)"', lock)
        sp1[name] = m.group(1) if m else "?"
    return ";".join(
        [
            cargo_prove.replace(" ", "_"),
            f"zkvm-rustc={zkvm_rustc}",
            f"host-rustc={host_rustc}",
            f"sp1-sdk={sp1['sp1-sdk']}",
            f"sp1-zkvm={sp1['sp1-zkvm']}",
            f"sp1-prover={sp1['sp1-prover']}",
            f"sp1-core-executor={sp1['sp1-core-executor']}",
            f"go={go}",
            f"gcc={gcc}",
        ]
    )


def parse_time_v(text: str) -> dict:
    """Parse the report of `/usr/bin/time -v` (GNU time)."""

    def grab(pattern: str) -> float:
        m = re.search(pattern, text)
        if not m:
            raise ValueError(f"time report lacks {pattern!r}")
        return float(m.group(1))

    def hms(s: str) -> float:
        secs = 0.0
        for p in s.split(":"):
            secs = secs * 60 + float(p)
        return secs

    wall = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (\S+)", text)
    return {
        "wall_s": hms(wall.group(1)),
        "user_s": grab(r"User time \(seconds\): (\S+)"),
        "sys_s": grab(r"System time \(seconds\): (\S+)"),
        "max_rss_kb": grab(r"Maximum resident set size \(kbytes\): (\d+)"),
        "pct_cpu": grab(r"Percent of CPU this job got: (\d+)%"),
    }


def concurrent_load() -> dict:
    """Load snapshot (AGENTS.md rule 5): loadavg plus the other heavy processes right now."""
    la = Path("/proc/loadavg").read_text().split()
    own = {os.getpid(), os.getppid()}
    heavy = []
    out = subprocess.run(
        ["ps", "-eo", "pid=,pcpu=,rss=,etimes=,comm="], capture_output=True, text=True, check=False
    ).stdout
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) != 5:
            continue
        pid, pcpu, rss, etimes, comm = parts
        if int(pid) in own or float(pcpu) < HEAVY_CPU_PCT:
            continue
        heavy.append((float(pcpu), f"{pid}:{comm}:{float(pcpu):.0f}%:{int(rss) // 1024}MB:{etimes}s"))
    heavy.sort(reverse=True)
    return {
        "loadavg1": float(la[0]),
        "loadavg5": float(la[1]),
        "loadavg15": float(la[2]),
        "other_heavy": [h[1] for h in heavy[:10]],
        "other_cpu_pct_sum": round(sum(h[0] for h in heavy), 1),
    }


def run_timed(cmd: list[str], cwd: Path, env: dict, log_stem: Path, timeout: int | None = None) -> dict:
    """Run `cmd` under `/usr/bin/time -v`; write `<stem>.{time,stdout,stderr}.txt` and `.load.json`."""
    log_stem.parent.mkdir(parents=True, exist_ok=True)
    load_start = concurrent_load()
    started = dt.datetime.now(dt.timezone.utc)
    with open(f"{log_stem}.stdout.txt", "w") as out, open(f"{log_stem}.stderr.txt", "w") as err:
        proc = subprocess.run(
            ["/usr/bin/time", "-v", "-o", f"{log_stem}.time.txt", "--", *cmd],
            cwd=cwd, env=env, stdout=out, stderr=err, timeout=timeout,
        )
    res = {
        "timestamp": started.isoformat(timespec="seconds"),
        "exit_code": proc.returncode,
    }
    res["load_end"] = concurrent_load()
    Path(f"{log_stem}.load.json").write_text(
        json.dumps({"start": load_start, "end": res["load_end"]}, indent=1) + "\n"
    )
    res["load_start"] = load_start
    time_txt = Path(f"{log_stem}.time.txt").read_text() if Path(f"{log_stem}.time.txt").exists() else ""
    if "Elapsed (wall clock" in time_txt:
        res.update(parse_time_v(time_txt))
    res["stdout"] = Path(f"{log_stem}.stdout.txt").read_text(errors="replace")
    res["stderr"] = Path(f"{log_stem}.stderr.txt").read_text(errors="replace")
    return res


def base_env() -> dict:
    """Environment for every measured run: local CPU prover only, never the network."""
    env = dict(os.environ)
    env["SP1_PROVER"] = "cpu"
    env.pop("NETWORK_PRIVATE_KEY", None)
    for k in list(env):
        if k.startswith("SP1_NETWORK") or k in ("SP1_PRIVATE_KEY",):
            env.pop(k)
    return env


def prover_env() -> dict:
    """base_env plus a check that the SP1 CLI is on PATH (i.e. env.sh was sourced)."""
    env = base_env()
    if subprocess.run(["which", "cargo-prove"], capture_output=True).returncode != 0:
        sys.exit("cargo-prove not on PATH; source experiments/p1-zkpdf-baseline/env.sh first")
    return env


def log(msg: str) -> None:
    """Progress line with a UTC timestamp (goes to the queue log)."""
    print(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_rows(csv_path: Path, rows: list[dict]) -> None:
    new = not csv_path.exists()
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SCHEMA, quoting=csv.QUOTE_MINIMAL)
        if new:
            w.writeheader()
        for r in rows:
            w.writerow(r)


def rows_for(
    meta: dict,
    config: dict,
    rep: int,
    metrics: list[tuple[str, float, str]],
    load: dict,
    valid_claim: int = 0,
) -> list[dict]:
    """Build schema rows: one per metric. `load` is {"start": ..., "end": ...} (rule 5).

    `valid_claim` is 1 only when the run proves the *positive* claim that zkPDF's benchmarks
    describe: exit code 0, substring_matches=1 and guest_ok=1 (see claims.csv).
    """
    out = []
    cfg = json.dumps(config, sort_keys=True, separators=(",", ":"))
    load_json = json.dumps(load, sort_keys=True, separators=(",", ":"))
    for metric, value, unit in metrics:
        out.append(
            {
                "timestamp": meta["timestamp"],
                "git_commit": meta["git_commit"],
                "host": meta["host"],
                "cpu_model": meta["cpu_model"],
                "cores": meta["cores"],
                "ram_gb": meta["ram_gb"],
                "os": meta["os"],
                "toolchain_versions": meta["toolchain_versions"],
                "system": meta["system"],
                "config": cfg,
                "repetition": rep,
                "metric": metric,
                "value": value,
                "unit": unit,
                "phase": meta["phase"],
                "concurrent_load": load_json,
                "valid_claim": int(valid_claim),
            }
        )
    return out


def read_rows(csv_path: Path) -> list[dict]:
    if not csv_path.exists():
        return []
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))
