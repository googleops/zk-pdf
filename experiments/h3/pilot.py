#!/usr/bin/env python3
"""R-exec-off, R-exec-strict and R-exec-prof (spec §3, §7 Phase 1 pilot).

Pilot selection (default): for each corpus × size_bin5 bin, the 2 R-native-accepted documents
with the smallest sha256 (up to 20 documents). `--all` selects every R-native-accepted document
(Phase 2). Each document runs with the plain ELF (`--lint off` and `--lint strict`) and, for the
§4 overhead/regions evidence, once with the profile ELF (`--lint strict`).

Scheduler: at most 8 executor jobs; each launch requires MemAvailable >= 16 GiB + est, est =
1.5 × the largest peak RSS so far for the same size_bin5 class (8 GiB before any data).
Timeout: 30 min per run. Resumable on (run, doc_id, elf_sha256).
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BASE_COLUMNS, BIN5, ELF, RAW, SPDF_EXEC, WORK, MemoryScheduler, append_row, bin5,
    config_json, load_snapshot, meta, read_csv, run_timed, sha256_bytes, sha256_file, write_csv,
)

EXEC_FIELDS = BASE_COLUMNS + ["equal", "native_code", "guest_code", "detail"]
PROF_FIELDS = EXEC_FIELDS + ["regions_json", "invocations_json"]
ELF_PROF = ELF.parent / "spdf-guest-prof"


def latest_native(docs: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for r in read_csv(RAW / "native.csv"):
        if r.get("status") == "no_c2_claim":
            continue
        prev = latest.get(r["doc_id"])
        if prev is None or r["timestamp"] >= prev["timestamp"]:
            latest[r["doc_id"]] = r
    return latest


def select(docs: list[dict], native: dict[str, dict], all_docs: bool = False) -> list[dict]:
    picked = []
    for corpus in ("D1", "D2"):
        pool = [d for d in docs if d["corpus"] == corpus and native.get(d["doc_id"], {}).get("status") == "accept"]
        if all_docs:
            picked.extend(pool)
            continue
        for label, _lo, _hi in BIN5:
            cand = sorted([d for d in pool if bin5(d["file_bytes"]) == label],
                          key=lambda d: d["sha256"])
            picked.extend(cand[:2])
    return sorted(picked, key=lambda d: (d["corpus"], int(d["file_bytes"])))


def existing_keys(path: Path, run_name: str) -> set[tuple[str, str]]:
    out = set()
    for r in read_csv(path):
        try:
            cfg = json.loads(r.get("config", "{}"))
        except json.JSONDecodeError:
            continue
        if cfg.get("run") == run_name:
            out.add((r.get("doc_id", ""), r.get("elf_sha256", "")))
    return out


def one(m: dict, doc: dict, run_name: str, lint: str, elf: Path, elf_sha: str,
        sched: MemoryScheduler) -> dict:
    size_class = bin5(doc["file_bytes"])
    timefile = WORK / "times" / f"{run_name}-{doc['doc_id']}.txt"
    cmd = [str(SPDF_EXEC), "execute", "--json", "--pdf", doc["path"],
           "--claim", "substring", "--text", doc["substring"], "--page", str(doc["page"]),
           "--hash-policy", "legacy-sha1", "--lint", lint, "--elf", str(elf)]
    est = sched.begin(size_class)
    start = load_snapshot()
    try:
        rc, out, err, wall, rss, timed_out = run_timed(cmd, timeout=1800, timefile=timefile)
    except BaseException:
        sched.end(size_class, est, 0)
        raise
    sched.end(size_class, est, rss)
    end = load_snapshot()
    try:
        j = json.loads(out)
    except json.JSONDecodeError:
        j = {}
    ok = bool(j)
    status = "host_timeout" if timed_out else ("ok" if ok else "error")
    guest = (j.get("guest") or {}).get("code", "")
    native = (j.get("native") or {}).get("code", "")
    cycles = j.get("cycles", "")
    detail = "" if ok else (err or out)[:400]
    row = {
        **m,
        "system": "spdf-exec",
        "config": config_json(run=run_name, corpus=doc["corpus"], doc_id=doc["doc_id"],
                              hash_policy="legacy-sha1", lint=lint, elf_sha256=elf_sha),
        "repetition": 1,
        "metric": "cycles",
        "value": cycles if cycles != "" else "",
        "unit": "instructions",
        "concurrent_load": f"start[{start}] end[{end}]",
        "elf_sha256": elf_sha,
        "corpus": doc["corpus"],
        "doc_id": doc["doc_id"],
        "sha256": doc["sha256"],
        "file_bytes": doc["file_bytes"],
        "page": doc["page"],
        "substring_sha256": sha256_bytes(doc["substring"].encode()),
        "lint": lint,
        "status": status,
        "code": guest or native,
        "cycles": cycles,
        "peak_rss_kb": rss,
        "wall_s": f"{wall:.3f}",
        "timing_class": "pilot",
        "equal": 1 if j.get("equal") else 0,
        "native_code": native,
        "guest_code": guest,
        "detail": detail,
    }
    if run_name == "R-exec-prof":
        row["regions_json"] = json.dumps(j.get("regions", {}), sort_keys=True,
                                         separators=(",", ":")) if j else ""
        row["invocations_json"] = json.dumps(j.get("region_invocations", {}), sort_keys=True,
                                             separators=(",", ":")) if j else ""
    log = RAW / "logs" / f"{run_name}-{doc['doc_id']}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"# cmd: {' '.join(cmd)}\n# exit={rc} status={status} wall={wall:.3f}s "
                   f"rss_kb={rss}\n## stdout\n{out}\n## stderr\n{err}\n", encoding="utf-8")
    return row


def main() -> int:
    workers = int(os.environ.get("H3_WORKERS", "8"))
    if not SPDF_EXEC.exists() or not ELF.exists() or not ELF_PROF.exists():
        print(f"missing binary/ELF: {SPDF_EXEC} {ELF} {ELF_PROF}", file=sys.stderr)
        return 1
    docs = read_csv(WORK / "docs.csv")
    native = latest_native(docs)
    all_docs = "--all" in sys.argv[1:]
    pilot = select(docs, native, all_docs)
    print(f"selected documents: {len(pilot)}" + (" (--all)" if all_docs else " (pilot)"))
    for d in pilot:
        print(f"  {d['corpus']} {d['doc_id']} {int(d['file_bytes'])} bytes {bin5(d['file_bytes'])}")
    write_csv(WORK / "pilot-selection.csv",
              ["corpus", "doc_id", "sha256", "file_bytes", "size_bin5", "page", "substring"],
              [{**d, "size_bin5": bin5(d["file_bytes"])} for d in pilot])
    m = meta()
    elf_sha = {"plain": sha256_file(ELF), "prof": sha256_file(ELF_PROF)}
    sched = MemoryScheduler(slots=8)

    plan = [("R-exec-off", "off", ELF, elf_sha["plain"]),
            ("R-exec-strict", "strict", ELF, elf_sha["plain"]),
            ("R-exec-prof", "strict", ELF_PROF, elf_sha["prof"])]
    for run_name, lint, elf, esha in plan:
        path = RAW / f"{run_name.replace('R-exec-', 'exec-')}.csv"
        done = existing_keys(path, run_name)
        todo = [d for d in pilot if (d["doc_id"], esha) not in done]
        print(f"{run_name}: {len(pilot) - len(todo)} present, {len(todo)} to run, elf={esha[:12]}")
        fields = PROF_FIELDS if run_name == "R-exec-prof" else EXEC_FIELDS
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(one, m, d, run_name, lint, elf, esha, sched): d for d in todo}
            for i, f in enumerate(as_completed(futs), 1):
                append_row(path, fields, f.result())
                if i % 5 == 0:
                    print(f"  {run_name} {i}/{len(todo)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
