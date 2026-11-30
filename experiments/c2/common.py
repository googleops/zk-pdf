"""Shared helpers for C2 (schema, host/toolchain record, timed runs, load snapshots)."""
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
P1 = Path(os.environ.get("P1_DIR", str(REPO / "experiments" / "p1-zkpdf-baseline")))
RAW = REPO / "results" / "raw" / "c2"

SCHEMA = [
    "timestamp", "git_commit", "host", "cpu_model", "cores", "ram_gb", "os",
    "toolchain_versions", "system", "config", "repetition", "metric", "value", "unit",
    "phase", "concurrent_load", "valid_claim",
]
HEAVY_CPU_PCT = 5.0
PHASE = "pilot"  # cycles are load-independent; wall times on a shared host are pilot per AGENTS rule 5
ZKPDF_COMMIT = "dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18"


def sh(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> str:
    return subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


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
    lock = (P1 / "vendor" / "zkpdf" / "circuits" / "Cargo.lock").read_text()
    sp1 = {}
    for name in ("sp1-sdk", "sp1-zkvm", "sp1-prover", "sp1-core-executor"):
        m = re.search(rf'name = "{re.escape(name)}"\nversion = "([^"]+)"', lock)
        sp1[name] = m.group(1) if m else "?"
    return ";".join([
        out(["cargo", "prove", "--version"]).replace(" ", "_"),
        "zkvm-rustc=" + out(["rustc", "+succinct", "--version"]).replace("rustc ", ""),
        "host-rustc=" + out(["rustc", "+1.87.0", "--version"]).replace("rustc ", ""),
        *[f"{k}={v}" for k, v in sp1.items()],
        "go=" + out(["go", "version"]).replace("go version ", ""),
        "gcc=" + out(["x86_64-conda-linux-gnu-gcc", "-dumpfullversion"]),
        "python=" + platform.python_version(),
    ])


def parse_time_v(text: str) -> dict:
    def grab(pattern: str) -> float:
        return float(re.search(pattern, text).group(1))
    def hms(s: str) -> float:
        secs = 0.0
        for part in s.split(":"):
            secs = secs * 60 + float(part)
        return secs
    wall = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (\S+)", text)
    return {"wall_s": hms(wall.group(1)), "user_s": grab(r"User time \(seconds\): (\S+)"),
            "sys_s": grab(r"System time \(seconds\): (\S+)"),
            "max_rss_kb": grab(r"Maximum resident set size \(kbytes\): (\d+)"),
            "pct_cpu": grab(r"Percent of CPU this job got: (\d+)%")}


def concurrent_load() -> dict:
    la = Path("/proc/loadavg").read_text().split()
    own = {os.getpid(), os.getppid()}
    out = subprocess.run(["ps", "-eo", "pid=,pcpu=,rss=,etimes=,comm="], capture_output=True,
                         text=True, check=False).stdout
    heavy = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) != 5:
            continue
        pid, pcpu, rss, etimes, comm = parts
        if int(pid) in own or float(pcpu) < HEAVY_CPU_PCT:
            continue
        heavy.append((float(pcpu), f"{pid}:{comm}:{float(pcpu):.0f}%:{int(rss) // 1024}MB:{etimes}s"))
    heavy.sort(reverse=True)
    return {"loadavg1": float(la[0]), "loadavg5": float(la[1]), "loadavg15": float(la[2]),
            "other_heavy": [h[1] for h in heavy[:10]],
            "other_cpu_pct_sum": round(sum(h[0] for h in heavy), 1)}


def run_timed(cmd: list[str], cwd: Path, env: dict, log_stem: Path) -> dict:
    log_stem.parent.mkdir(parents=True, exist_ok=True)
    start = concurrent_load()
    started = dt.datetime.now(dt.timezone.utc)
    with open(f"{log_stem}.stdout.txt", "w") as out, open(f"{log_stem}.stderr.txt", "w") as err:
        proc = subprocess.run(["/usr/bin/time", "-v", "-o", f"{log_stem}.time.txt", "--", *cmd],
                              cwd=cwd, env=env, stdout=out, stderr=err)
    end = concurrent_load()
    Path(f"{log_stem}.load.json").write_text(
        json.dumps({"start": start, "end": end}, indent=1) + "\n")
    time_txt = Path(f"{log_stem}.time.txt").read_text() if Path(f"{log_stem}.time.txt").exists() else ""
    res = {"timestamp": started.isoformat(timespec="seconds"), "exit_code": proc.returncode,
           "load_start": start, "load_end": end,
           "stdout": Path(f"{log_stem}.stdout.txt").read_text(errors="replace"),
           "stderr": Path(f"{log_stem}.stderr.txt").read_text(errors="replace")}
    if "Elapsed (wall clock" in time_txt:
        res.update(parse_time_v(time_txt))
    return res


def base_env() -> dict:
    env = dict(os.environ)
    env["SP1_PROVER"] = "cpu"
    for k in list(env):
        if k.startswith("SP1_NETWORK") or k in ("SP1_PRIVATE_KEY", "NETWORK_PRIVATE_KEY"):
            env.pop(k)
    return env


def prover_env() -> dict:
    env = base_env()
    if subprocess.run(["which", "cargo-prove"], capture_output=True).returncode != 0:
        raise SystemExit("cargo-prove not on PATH; source the P1 env.sh first")
    return env


def log(msg: str) -> None:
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


def rows_for(meta: dict, config: dict, rep: int, metrics: list[tuple[str, float, str]],
             load: dict, valid_claim: int = 0) -> list[dict]:
    cfg = json.dumps(config, sort_keys=True, separators=(",", ":"))
    load_json = json.dumps(load, sort_keys=True, separators=(",", ":"))
    return [{"timestamp": meta["timestamp"], "git_commit": meta["git_commit"],
             "host": meta["host"], "cpu_model": meta["cpu_model"], "cores": meta["cores"],
             "ram_gb": meta["ram_gb"], "os": meta["os"],
             "toolchain_versions": meta["toolchain_versions"], "system": meta["system"],
             "config": cfg, "repetition": rep, "metric": metric, "value": value, "unit": unit,
             "phase": meta["phase"], "concurrent_load": load_json, "valid_claim": int(valid_claim)}
            for metric, value, unit in metrics]


def read_rows(csv_path: Path) -> list[dict]:
    if not csv_path.exists():
        return []
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))
