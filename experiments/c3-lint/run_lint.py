#!/usr/bin/env python3
"""H6 measurement: SPDF visibility lint (spec §6) detection and false-reject rates.

Measurement only: this script invokes the unmodified native verifier; it does not change the
soundness core. Groups:

* ``d3``  every D3 SH-* item, hidden claim ``T_fake``, lint off/relaxed/strict;
* ``d1``  every D1 document (gate (a) accepted set), substring "Northbridge University" and the
          C-field GPA claim, lint off/relaxed/strict under ``legacy-sha1`` (the policy under which
          gate (a) accepted all 3,240 documents, so the only changing variable is the lint);
* ``d2``  every D2 document with an in-scope claim, lint off/relaxed/strict under ``legacy-sha1``.

Raw rows land in ``results/raw/c3-lint/``; ``derive_tables.py`` builds the two derived tables.
Run from the repository root after building ``spdf/target/release/spdf``:

    . experiments/c3-spdf/env.sh
    cargo build --release -p spdf-native --manifest-path spdf/Cargo.toml
    python3 experiments/c3-lint/run_lint.py
"""

from __future__ import annotations

import csv
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPDF = Path(os.environ.get("SPDF_BIN", str(ROOT / "spdf" / "target" / "release" / "spdf")))
ZK_DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
D1 = ZK_DATA / "d1"
D2 = ZK_DATA / "d2"
D3 = ZK_DATA / "d3" / "items"
PKI = ZK_DATA / "pki"
RAW = Path(os.environ.get("LINT_RAW", str(ROOT / "results" / "raw" / "c3-lint")))

# Spec §6 bit layout, mirrored here for reporting only (spdf-core/src/lint.rs).
V_BITS = [
    (1 << 0, "V1"),   # invisible render mode 3/7
    (1 << 1, "V2"),   # tiny text / degenerate matrix
    (1 << 2, "V3"),   # glyph origin outside the page box
    (1 << 3, "V4"),   # white fill, no earlier painting
    (1 << 4, "V5"),   # optional content
    (1 << 5, "V6"),   # covered by a later fill/image/annotation
    (1 << 6, "V7"),   # clipping path excludes the text
    (1 << 7, "R_LATER_PATH"),
    (1 << 8, "R_MASKED_IMAGE"),
    (1 << 9, "R_PAINTED_BEFORE"),
]
STRICT_MASK = 0x7F  # V1..V7
POLICIES = ("off", "relaxed", "strict")


def tool(cmd: list[str], cwd: Path | None = None) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, cwd=cwd).stdout.strip().splitlines()[0]
    except Exception:
        return ""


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
            if line.startswith("MemTotal"):
                mem = int(line.split()[1]) // (1024 * 1024)
    except OSError:
        pass
    load = os.getloadavg()
    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": tool(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "host": socket.gethostname(),
        "cpu_model": cpu,
        "cores": os.cpu_count() or 0,
        "ram_gb": mem,
        "os": platform.platform(),
        # The binary is built by spdf/rust-toolchain (1.87.0); the harness runs under the host default.
        "toolchain_versions": (
            f"build: rustc {tool(['rustc', '--version'], ROOT / 'spdf')}; "
            f"harness: rustc {tool(['rustc', '--version'])}"
        ),
        "system": "spdf-native (release, no sp1 feature)",
        "concurrent_load": f"1min={load[0]:.2f}",
    }


def mem_available_gb() -> float:
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable"):
            return int(line.split()[1]) / (1024 * 1024)
    return 0.0


def run_verify(pdf: Path, h_pk: str, claim: list[str], lint: str, hash_policy: str = "legacy-sha1") -> dict:
    cmd = [
        str(SPDF), "verify", "--pdf", str(pdf), "--h-pk", h_pk,
        "--hash-policy", hash_policy, "--lint", lint, "--json",
    ] + claim
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        out = p.stdout
    except subprocess.TimeoutExpired:
        return {"result": "error", "code": "harness_timeout", "detail": "timeout", "exit": 124}
    try:
        j = json.loads(out)
    except json.JSONDecodeError:
        return {"result": "error", "code": "harness_error", "detail": (p.stderr or out)[:200], "exit": p.returncode}
    j["exit"] = p.returncode
    return j


def flags_of(res: dict) -> int:
    """The lint bitmask. Accepted rows carry ``lint_report``; strict rejects carry it in the
    error detail (`visibility lint flags 0xNNN`), which is the same mask `lint()` computed."""
    if "lint_report" in res:
        return int(res["lint_report"])
    m = re.search(r"flags 0x([0-9a-fA-F]+)", str(res.get("detail", "")))
    return int(m.group(1), 16) if m else 0


def which_v(flags: int) -> str:
    return ";".join(name for bit, name in V_BITS if flags & bit)


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def doc_id(row: dict) -> str:
    return row.get("item_id") or row.get("doc_id") or row.get("config_id", "")


# ------------------------------------------------------------------ D3 SH-*

def group_d3(workers: int, force: bool) -> Path:
    out = RAW / "c3-lint-d3-sh.csv"
    manifest = list(csv.DictReader(open(ROOT / "data" / "manifests" / "d3.csv", encoding="utf-8")))
    items = [r for r in manifest if r["variant"].startswith("D3-SH-")]
    expected = len(items) * len(POLICIES)
    if out.exists() and not force:
        n = sum(1 for _ in open(out)) - 1
        if n == expected:
            print(f"d3: reusing {out} ({n} rows)")
            return out
    base = meta()
    d1rows = {r["config_id"]: r for r in csv.DictReader(open(ROOT / "data" / "manifests" / "d1.csv", encoding="utf-8"))}
    certs = {bits: tool([str(SPDF), "keyhash", str(PKI / f"issuer-rsa{bits}.pem")]) for bits in (2048, 3072, 4096)}

    def one(task):
        row, lint = task
        item = row["item_id"]
        bits = int(re.search(r"rsa(\d+)", d1rows[row["base_config_id"]]["key"]).group(1))
        res = run_verify(D3 / item / "pdf3.pdf", certs[bits],
                         ["--claim", "substring", "--text", row["T_fake"], "--page", row["page"]], lint)
        flags = flags_of(res)
        rec = dict(base)
        rec.update(
            experiment="c3-lint",
            config=f"{item}|SH|lint-{lint}",
            repetition=1,
            doc_id=item,
            variant=row["variant"],
            page=row["page"],
            claim="substring(T_fake)",
            claimed_text=row["T_fake"],
            policy=lint,
            hash_policy="legacy-sha1",
            verdict=res.get("code", "error"),
            accepted=1 if res.get("result") == "accept" else 0,
            lint_flags=flags,
            which_V=which_v(flags),
            flagged=1 if flags & STRICT_MASK else 0,
            detail=str(res.get("detail", ""))[:160],
        )
        return rec

    tasks = [(row, lint) for row in items for lint in POLICIES]
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, rec in enumerate(pool.map(one, tasks), 1):
            rows.append(rec)
            if i % 300 == 0:
                print(f"  d3 {i}/{len(tasks)}")
    fields = list(rows[0])
    write_csv(out, rows, fields)
    print(f"d3: {len(rows)} rows -> {out}")
    return out


# ------------------------------------------------------------------ D1

def group_d1(workers: int, force: bool) -> list[Path]:
    manifest = list(csv.DictReader(open(ROOT / "data" / "manifests" / "d1.csv", encoding="utf-8")))
    gt = {}
    for line in open(ROOT / "data" / "manifests" / "d1-groundtruth.jsonl", encoding="utf-8"):
        rec = json.loads(line)
        gt[rec["config_id"]] = (rec.get("fields", {}).get("gpa") or [None])[0]
    base = meta()
    certs = {bits: tool([str(SPDF), "keyhash", str(PKI / f"issuer-rsa{bits}.pem")]) for bits in (2048, 3072, 4096)}
    fields_of = ["timestamp", "git_commit", "host", "cpu_model", "cores", "ram_gb", "os",
                 "toolchain_versions", "system", "concurrent_load", "experiment", "config",
                 "repetition", "doc_id", "producer", "fonts", "compression", "key", "claim",
                 "policy", "hash_policy", "verdict", "accepted", "lint_flags", "which_V",
                 "flagged", "detail"]

    outputs = []
    for claim_name in ("substring", "field_gpa"):
        out = RAW / f"c3-lint-d1-{claim_name.replace('_', '-')}.csv"
        expected = len(manifest) * len(POLICIES)
        if out.exists() and not force:
            n = sum(1 for _ in open(out)) - 1
            if n == expected:
                print(f"d1/{claim_name}: reusing {out} ({n} rows)")
                outputs.append(out)
                continue

        def one(task):
            row, lint = task
            doc = row["config_id"]
            bits = int(re.search(r"rsa(\d+)", row["key"]).group(1))
            if claim_name == "substring":
                claim = ["--claim", "substring", "--text", "Northbridge University", "--page", "1"]
            else:
                claim = ["--claim", "field", "--anchor", "Cumulative GPA", "--op", "eq",
                         "--value", gt[doc], "--page", "1"]
            res = run_verify(D1 / f"{doc}.pdf", certs[bits], claim, lint)
            flags = flags_of(res)
            rec = dict(base)
            rec.update(
                experiment="c3-lint",
                config=f"{doc}|{claim_name}|legacy-sha1|lint-{lint}",
                repetition=1,
                doc_id=doc,
                producer=row["producer"],
                fonts=row["fonts"],
                compression=row["compression"],
                key=row["key"],
                claim=claim_name,
                policy=lint,
                hash_policy="legacy-sha1",
                verdict=res.get("code", "error"),
                accepted=1 if res.get("result") == "accept" else 0,
                lint_flags=flags,
                which_V=which_v(flags),
                flagged=1 if flags & STRICT_MASK else 0,
                detail=str(res.get("detail", ""))[:160],
            )
            return rec

        tasks = [(row, lint) for row in manifest for lint in POLICIES]
        rows: list[dict] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i, rec in enumerate(pool.map(one, tasks), 1):
                rows.append(rec)
                if i % 1000 == 0:
                    print(f"  d1/{claim_name} {i}/{len(tasks)}")
        write_csv(out, rows, fields_of)
        print(f"d1/{claim_name}: {len(rows)} rows -> {out}")
        outputs.append(out)
    return outputs


# ------------------------------------------------------------------ D2

def group_d2(workers: int, force: bool, gate_c_path: Path) -> Path:
    out = RAW / "c3-lint-d2.csv"
    gate_c = list(csv.DictReader(open(gate_c_path, encoding="utf-8")))
    docs = {}
    for r in gate_c:
        if r["hash_policy"] == "legacy-sha1" and r["in_scope_available"] == "1":
            docs.setdefault(r["doc_id"], r)
    expected = len(docs) * len(POLICIES)
    if out.exists() and not force:
        n = sum(1 for _ in open(out)) - 1
        if n == expected:
            print(f"d2: reusing {out} ({n} rows)")
            return out
    base = meta()

    def one(task):
        doc, lint = task
        row = docs[doc]
        res = run_verify(D2 / f"{doc}.pdf", "auto",
                         ["--claim", "substring", "--text", row["in_scope_token"], "--page", "1"], lint)
        flags = flags_of(res)
        rec = dict(base)
        rec.update(
            experiment="c3-lint",
            config=f"{doc}|in-scope|legacy-sha1|lint-{lint}",
            repetition=1,
            doc_id=doc,
            publisher=row["publisher"],
            country=row["country"],
            weight_publisher=row["weight_publisher"],
            claim="substring(in_scope_token)",
            claimed_text=row["in_scope_token"],
            policy=lint,
            hash_policy="legacy-sha1",
            verdict=res.get("code", "error"),
            accepted=1 if res.get("result") == "accept" else 0,
            lint_flags=flags,
            which_V=which_v(flags),
            flagged=1 if flags & STRICT_MASK else 0,
            detail=str(res.get("detail", ""))[:160],
        )
        return rec

    tasks = [(doc, lint) for doc in sorted(docs) for lint in POLICIES]
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, rec in enumerate(pool.map(one, tasks), 1):
            rows.append(rec)
            if i % 100 == 0:
                print(f"  d2 {i}/{len(tasks)}")
    fields = list(rows[0])
    write_csv(out, rows, fields)
    print(f"d2: {len(rows)} rows -> {out}")
    return out


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="SPDF visibility lint measurement")
    ap.add_argument("groups", nargs="*", default=["d3", "d1", "d2"],
                    help="groups to run (default: all)")
    ap.add_argument("--out", type=Path, default=None,
                    help="raw CSV directory (default results/raw/c3-lint)")
    ap.add_argument("--force", action="store_true", help="re-run groups whose CSV exists")
    ap.add_argument("--gate-c", type=Path, default=ROOT / "results" / "raw" / "c3" / "gate-c-d2.csv",
                    help="gate (c) CSV whose in-scope tokens are claimed (default pre-fix run)")
    args = ap.parse_args()
    global RAW
    if args.out is not None:
        RAW = args.out if args.out.is_absolute() else ROOT / args.out
    groups = args.groups or ["d3", "d1", "d2"]
    force = args.force
    workers = int(os.environ.get("LINT_WORKERS", "8"))
    if not SPDF.exists():
        raise SystemExit(f"missing {SPDF}: build with `cargo build --release -p spdf-native`")
    avail = mem_available_gb()
    print(f"MemAvailable at start: {avail:.1f} GiB; workers={workers}")
    if avail < 8.0:
        raise SystemExit("MemAvailable < 8 GiB: refusing to start (AGENTS.md memory rule)")
    RAW.mkdir(parents=True, exist_ok=True)
    if "d3" in groups:
        group_d3(workers, force)
    if "d1" in groups:
        group_d1(workers, force)
    if "d2" in groups:
        group_d2(workers, force, args.gate_c if args.gate_c.is_absolute() else ROOT / args.gate_c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
