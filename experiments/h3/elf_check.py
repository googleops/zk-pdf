#!/usr/bin/env python3
"""§4 check: the plain (feature-off) ELF is unaffected by the `profile` code.

Runs the pre-instrumentation ELF (`spdf/elf/spdf-guest-preinstrumentation`) on the pilot
documents with `--lint strict` and compares, per document, the committed guest output and the
executor cycle count with the plain-ELF R-exec-strict rows. Writes
`experiments/h3/work/elf-equality.csv`. Exits 1 if any document differs.
"""
from __future__ import annotations

import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ELF, RAW, SPDF_EXEC, WORK, MemoryScheduler, bin5, read_csv, run_timed, sha256_file,
)

BASELINE = ELF.parent / "spdf-guest-preinstrumentation"


def main() -> int:
    docs = {d["doc_id"]: d for d in read_csv(WORK / "docs.csv")}
    sel = read_csv(WORK / "pilot-selection.csv")
    plain = {r["doc_id"]: r for r in read_csv(RAW / "exec-strict.csv") if r.get("status") == "ok"}
    base_sha = sha256_file(BASELINE)
    plain_sha = sha256_file(ELF)
    print(f"baseline ELF {base_sha}\nplain ELF    {plain_sha}")
    sched = MemoryScheduler(slots=4)

    def one(doc):
        d = docs[doc["doc_id"]]
        size_class = bin5(d["file_bytes"])
        est = sched.begin(size_class)
        cmd = [str(SPDF_EXEC), "execute", "--json", "--pdf", d["path"], "--claim", "substring",
               "--text", d["substring"], "--page", str(d["page"]), "--hash-policy", "legacy-sha1",
               "--lint", "strict", "--elf", str(BASELINE)]
        try:
            rc, out, err, wall, rss, timed_out = run_timed(
                cmd, timeout=1800, timefile=WORK / "times" / f"baseline-{d['doc_id']}.txt")
        except BaseException:
            sched.end(size_class, est, 0)
            raise
        sched.end(size_class, est, rss)
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            j = {}
        p = plain.get(d["doc_id"], {})
        guest_b = json.dumps(j.get("guest", {}), sort_keys=True)
        try:
            guest_p = json.dumps(json.loads(p.get("config", "{}")), sort_keys=True)
        except json.JSONDecodeError:
            guest_p = ""
        # The plain row stores the guest code/native code, not the full JSON; compare the fields
        # that define the committed output: cycles, equal, guest code, native code.
        same = (str(j.get("cycles", "")) == p.get("cycles", "")
                and (1 if j.get("equal") else 0) == int(p.get("equal", "0") or 0)
                and (j.get("guest") or {}).get("code", "") == p.get("guest_code", "")
                and (j.get("native") or {}).get("code", "") == p.get("native_code", ""))
        return {
            "corpus": d["corpus"], "doc_id": d["doc_id"], "file_bytes": d["file_bytes"],
            "size_bin5": size_class,
            "baseline_elf_sha256": base_sha, "plain_elf_sha256": plain_sha,
            "baseline_cycles": j.get("cycles", ""), "plain_cycles": p.get("cycles", ""),
            "baseline_guest_code": (j.get("guest") or {}).get("code", ""),
            "plain_guest_code": p.get("guest_code", ""),
            "baseline_equal": 1 if j.get("equal") else 0, "plain_equal": p.get("equal", ""),
            "match": 1 if same else 0, "status": "host_timeout" if timed_out else "ok",
            "wall_s": f"{wall:.3f}", "peak_rss_kb": rss,
        }

    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for f in as_completed([pool.submit(one, d) for d in sel]):
            rows.append(f.result())
    rows.sort(key=lambda r: (r["corpus"], int(r["file_bytes"])))
    fields = list(rows[0]) if rows else []
    path = WORK / "elf-equality.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["match"] != 1]
    print(f"{len(rows)} documents compared, {len(bad)} differ; wrote {path}")
    for r in bad:
        print("DIFF", r)
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
