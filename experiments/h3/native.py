#!/usr/bin/env python3
"""R-native and R-native-diag (spec §3).

R-native: `spdf verify --json --lint strict --hash-policy legacy-sha1` on every document with a
C2 claim. R-native-diag: only where the reject code is `claim_mismatch`, run `spdf text` and
`spdf text --annotations` and record the three booleans from §3.

Resumable: rows already present for the same (run, doc_id, verifier sha256) are skipped.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BASE_COLUMNS, RAW, SPDF, WORK, append_row, config_json, load_snapshot, meta, read_csv,
    run, sha256_bytes, sha256_file,
)

NATIVE_FIELDS = BASE_COLUMNS + ["detail"]
DIAG_FIELDS = BASE_COLUMNS + ["substring_in_text_S", "substring_in_annotation_text",
                              "substring_in_text_ws_free", "detail"]


def binary_sha() -> str:
    return sha256_file(SPDF)


def existing_keys(path: Path, run_name: str) -> set[tuple[str, str]]:
    keys = set()
    for r in read_csv(path):
        try:
            cfg = json.loads(r.get("config", "{}"))
        except json.JSONDecodeError:
            continue
        if cfg.get("run") != run_name:
            continue
        keys.add((r.get("doc_id", ""), cfg.get("native_binary_sha256", "")))
    return keys


def base(meta_row: dict, run_name: str, doc: dict, page, lint: str, bin_sha: str,
         start: str, end: str, metric: str, value, unit: str) -> dict:
    return {
        **meta_row,
        "system": "spdf-native",
        "config": config_json(run=run_name, corpus=doc["corpus"], doc_id=doc["doc_id"],
                              hash_policy="legacy-sha1", lint=lint,
                              native_binary_sha256=bin_sha),
        "repetition": 1,
        "metric": metric,
        "value": value,
        "unit": unit,
        "concurrent_load": f"start[{start}] end[{end}]",
        "elf_sha256": "",
        "corpus": doc["corpus"],
        "doc_id": doc["doc_id"],
        "sha256": doc["sha256"],
        "file_bytes": doc["file_bytes"],
        "page": page,
        "substring_sha256": sha256_bytes(doc["substring"].encode()) if doc["substring"] else "",
        "lint": lint,
        "cycles": "",
        "peak_rss_kb": "",
        "timing_class": "pilot",
    }


def run_native(meta_row: dict, doc: dict, bin_sha: str) -> dict:
    start = load_snapshot()
    if doc["claim_source"] != "c2":
        end = load_snapshot()
        row = base(meta_row, "R-native", doc, "", "strict", bin_sha, start, end,
                   "verdict", "no_c2_claim", "code")
        row.update(status="no_c2_claim", code="", detail="no C2 claim for this document")
        return row
    cmd = [str(SPDF), "verify", "--json", "--lint", "strict", "--hash-policy", "legacy-sha1",
           "--pdf", doc["path"], "--claim", "substring", "--text", doc["substring"],
           "--page", str(doc["page"])]
    rc, out, err, wall = run(cmd, timeout=1800)
    end = load_snapshot()
    j = {}
    try:
        j = json.loads(out)
    except json.JSONDecodeError:
        pass
    if j:
        status = "accept" if j.get("result") == "accept" else "reject"
        code = j.get("code", "")
        detail = j.get("detail", "")
    else:
        status, code, detail = "error", "harness_error", (err or out)[:400]
    row = base(meta_row, "R-native", doc, doc["page"], "strict", bin_sha, start, end,
               "verdict", code, "code")
    row.update(status=status, code=code, detail=detail, wall_s=f"{wall:.3f}")
    return row


def run_diag(meta_row: dict, doc: dict, bin_sha: str) -> dict:
    start = load_snapshot()
    t0 = time.monotonic()
    def text_of(extra: list[str]) -> tuple[str, str]:
        cmd = [str(SPDF), "text", "--pdf", doc["path"], "--page", str(doc["page"]),
               "--json"] + extra
        rc, out, err, _w = run(cmd, timeout=1800)
        if rc != 0:
            return "", (err or out)[:400]
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            return "", out[:400]
        return j.get("text", j.get("annotation_text", "")), ""

    text, terr = text_of([])
    annotation, aerr = text_of(["--annotations"])
    end = load_snapshot()
    sub = doc["substring"]
    ws = lambda s: "".join(s.split())
    row = base(meta_row, "R-native-diag", doc, doc["page"], "strict", bin_sha, start, end,
               "native_diag", 1 if not (terr or aerr) else 0, "bool")
    row.update(
        status="ok" if not (terr or aerr) else "error",
        code="",
        substring_in_text_S=1 if text and sub in text else 0,
        substring_in_annotation_text=1 if annotation and sub in annotation else 0,
        substring_in_text_ws_free=1 if text and ws(sub) in ws(text) else 0,
        detail="; ".join(x for x in [f"text:{terr}" if terr else "",
                                     f"annotations:{aerr}" if aerr else ""] if x),
        wall_s=f"{time.monotonic() - t0:.3f}",
    )
    return row


def main() -> int:
    import os
    workers = int(os.environ.get("H3_WORKERS", "8"))
    if not SPDF.exists():
        print(f"missing binary {SPDF}", file=sys.stderr)
        return 1
    docs = read_csv(WORK / "docs.csv")
    if not docs:
        print("run resolve.py first", file=sys.stderr)
        return 1
    bin_sha = binary_sha()
    m = meta()

    native_path = RAW / "native.csv"
    done = existing_keys(native_path, "R-native")
    todo = [d for d in docs if (d["doc_id"], bin_sha) not in done]
    print(f"R-native: {len(docs) - len(todo)} present, {len(todo)} to run (verifier {bin_sha[:12]})")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(run_native, m, d, bin_sha): d for d in todo}
        for i, f in enumerate(as_completed(futs), 1):
            row = f.result()
            append_row(native_path, NATIVE_FIELDS, row)
            if i % 50 == 0:
                print(f"  native {i}/{len(todo)}")

    # Diagnostics: latest R-native row per doc with code == claim_mismatch.
    latest: dict[str, dict] = {}
    for r in read_csv(native_path):
        try:
            cfg = json.loads(r.get("config", "{}"))
        except json.JSONDecodeError:
            continue
        if cfg.get("run") == "R-native" and cfg.get("native_binary_sha256") == bin_sha:
            prev = latest.get(r["doc_id"])
            if prev is None or r["timestamp"] >= prev["timestamp"]:
                latest[r["doc_id"]] = r
    by_id = {d["doc_id"]: d for d in docs}
    diag_todo = [by_id[k] for k, r in latest.items()
                 if r.get("code") == "claim_mismatch" and k in by_id]
    diag_path = RAW / "native-diag.csv"
    diag_done = existing_keys(diag_path, "R-native-diag")
    diag_todo = [d for d in diag_todo if (d["doc_id"], bin_sha) not in diag_done]
    print(f"R-native-diag: {len(diag_todo)} claim_mismatch documents to run")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(run_diag, m, d, bin_sha): d for d in diag_todo}
        for i, f in enumerate(as_completed(futs), 1):
            append_row(diag_path, DIAG_FIELDS, f.result())
            if i % 25 == 0:
                print(f"  diag {i}/{len(diag_todo)}")

    rows = read_csv(native_path)
    status: dict[str, int] = {}
    for r in rows:
        status[r["status"]] = status.get(r["status"], 0) + 1
    print("native status counts:", status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
