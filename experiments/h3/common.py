"""Shared helpers for the H3' harness (v2 spec, tasks/h3-efficiency.md).

Every raw row carries the AGENTS.md rule-2 metadata plus `concurrent_load`; all wall times are
`pilot`. Cycle counts from the SP1 executor are load-independent.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import shlex
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw" / "h3"
DER = ROOT / "results" / "derived"
WORK = ROOT / "experiments" / "h3" / "work"

SPDF = ROOT / "spdf" / "target" / "debug" / "spdf"
SPDF_EXEC = ROOT / "spdf" / "target" / "release" / "spdf"
ELF = ROOT / "spdf" / "elf" / "spdf-guest"
ELF_PROF = ROOT / "spdf" / "elf" / "spdf-guest-prof"

# size_bin3 boundaries in bytes (KB = 1000), [lo, hi)
BIN3 = [
    ("<10 KB", 0, 10_000),
    ("10-250 KB", 10_000, 250_000),
    (">=250 KB", 250_000, 1 << 62),
]
# size_bin5 boundaries in KiB (1 KiB = 1024 bytes), [lo, hi)
BIN5 = [
    ("<32 KiB", 0, 32 * 1024),
    ("32-128 KiB", 32 * 1024, 128 * 1024),
    ("128-512 KiB", 128 * 1024, 512 * 1024),
    ("512-2048 KiB", 512 * 1024, 2048 * 1024),
    (">=2048 KiB", 2048 * 1024, 1 << 62),
]

# Raw row columns required by spec §6, plus per-run fields needed by §3/§4.
BASE_COLUMNS = [
    "timestamp", "git_commit", "host", "cpu_model", "cores", "ram_gb", "os",
    "toolchain_versions", "system", "config", "repetition", "metric", "value", "unit",
    "concurrent_load", "elf_sha256", "corpus", "doc_id", "sha256", "file_bytes", "page",
    "substring_sha256", "lint", "status", "code", "cycles", "peak_rss_kb", "wall_s",
    "timing_class",
]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sh(cmd: list[str], timeout: int = 20) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout.strip().splitlines()[0] if p.stdout.strip() else ""
    except Exception:
        return ""


def load_snapshot() -> str:
    """1-min loadavg plus the five largest-RSS processes (AGENTS rule 5)."""
    try:
        la = os.getloadavg()[0]
    except OSError:
        la = float("nan")
    try:
        p = subprocess.run(
            ["ps", "-eo", "pid=,comm=,rss=", "--sort=-rss"],
            capture_output=True, text=True, timeout=20,
        )
        procs = []
        for line in p.stdout.splitlines()[:7]:
            parts = line.split()
            if len(parts) >= 3:
                procs.append(f"{parts[1]}(pid={parts[0]},{int(parts[2]) // 1024}MB)")
        return f"1min={la:.2f}; top_rss=" + ",".join(procs)
    except Exception:
        return f"1min={la:.2f}; top_rss=?"


def mem_available_gb() -> float:
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / (1024 * 1024)
    except OSError:
        pass
    return 0.0


def meta() -> dict:
    cpu = ""
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    mem = 0
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                mem = int(line.split()[1]) // (1024 * 1024)
    except OSError:
        pass
    lock = ROOT / "spdf" / "Cargo.lock"
    sp1sdk = ""
    try:
        m = re.search(r'name = "sp1-sdk"\nversion = "([^"]+)"', lock.read_text(encoding="utf-8"))
        if m:
            sp1sdk = m.group(1)
    except OSError:
        pass
    rustc = _sh([str(Path.home() / ".cargo" / "bin" / "rustc"), "--version"])
    prove = _sh([str(Path.home() / ".sp1" / "bin" / "cargo-prove"), "--version"])
    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": _sh(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "host": socket.gethostname(),
        "cpu_model": cpu,
        "cores": os.cpu_count() or 0,
        "ram_gb": mem,
        "os": platform.platform(),
        "toolchain_versions": f"host-rustc={rustc}; {prove}; sp1-sdk={sp1sdk}; python={platform.python_version()}",
    }


def run(cmd: list[str], timeout: int = 300) -> tuple[int, str, str, float]:
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr, time.monotonic() - t0
    except subprocess.TimeoutExpired:
        return 124, "", f"host_timeout exceeded {timeout}s", time.monotonic() - t0


def run_timed(cmd: list[str], timeout: int = 1800, timefile: Path | None = None):
    """Run under /usr/bin/time -v; kill the whole process group on timeout.

    Returns (exit_code, stdout, stderr, wall_s, peak_rss_kb, timed_out).
    """
    timefile = timefile or (WORK / "time.txt")
    timefile.parent.mkdir(parents=True, exist_ok=True)
    full = ["/usr/bin/time", "-v", "-o", str(timefile)] + cmd
    t0 = time.monotonic()
    p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    timed_out = False
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(os.getpgid(p.pid), 9)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
    wall = time.monotonic() - t0
    rss, twall = "", ""
    try:
        txt = timefile.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", txt)
        rss = m.group(1) if m else ""
        m = re.search(r"Elapsed \(wall clock\) time \([^)]*\): ([0-9:.]+)", txt)
        twall = m.group(1) if m else ""
        if twall and ":" in twall:
            parts = [float(x) for x in twall.split(":")]
            wall = parts[-1] + 60 * parts[-2] + (3600 * parts[-3] if len(parts) > 2 else 0)
    except OSError:
        pass
    return p.returncode, out, err, wall, rss, timed_out


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_row(path: Path, fields: list[str], row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
        f.flush()
        os.fsync(f.fileno())


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def json_last(out: str) -> dict:
    for line in reversed(out.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {}


def bin3(n: int | str) -> str:
    n = int(n)
    for label, lo, hi in BIN3:
        if lo <= n < hi:
            return label
    return BIN3[-1][0]


def bin5(n: int | str) -> str:
    n = int(n)
    for label, lo, hi in BIN5:
        if lo <= n < hi:
            return label
    return BIN5[-1][0]


def config_json(**kw) -> str:
    return json.dumps({k: v for k, v in sorted(kw.items())}, separators=(",", ":"), sort_keys=True)


class MemoryScheduler:
    """At most `slots` executor jobs; each launch needs MemAvailable ≥ 16 GiB + est.

    est = 1.5 × the largest peak RSS seen so far for the same size_bin5 class, or 8 GiB before
    any data exists (§6). In-flight jobs' estimates are reserved too, so the guard holds while
    several runs overlap.
    """

    def __init__(self, slots: int = 8):
        import threading
        self.slots = slots
        self.lock = threading.Lock()
        self.inflight = 0
        self.reserved_gb = 0.0
        self.class_peak_kb: dict[str, int] = {}

    def begin(self, size_class: str, timeout_s: int = 7200) -> float:
        t0 = time.monotonic()
        while True:
            with self.lock:
                peak = self.class_peak_kb.get(size_class, 0)
                est = 8.0 if peak == 0 else 1.5 * peak / (1024 * 1024)
                avail = mem_available_gb()
                if self.inflight < self.slots and avail >= 16.0 + est + self.reserved_gb:
                    self.inflight += 1
                    self.reserved_gb += est
                    return est
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError(f"memory guard waited {timeout_s}s for {size_class}")
            time.sleep(5)

    def end(self, size_class: str, est_gb: float, peak_rss_kb: int | str) -> None:
        with self.lock:
            self.inflight -= 1
            self.reserved_gb -= est_gb
            try:
                kb = int(peak_rss_kb)
            except (TypeError, ValueError):
                kb = 0
            if kb > self.class_peak_kb.get(size_class, 0):
                self.class_peak_kb[size_class] = kb
