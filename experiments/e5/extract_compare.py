#!/usr/bin/env python3
"""E5: differential page-1 text extraction — SPDF vs Poppler vs MuPDF.

Measurement only. Reads PDFs from $ZK_DATA, runs three extractors on page 1,
normalizes (Unicode NFC, whitespace collapsed), and writes per-extractor hashes and
per-pair agreement metrics. Raw text is kept for every character-level disagreement
(bounded) so the taxonomy can be reproduced from the committed artifacts.

Usage:
  python3 experiments/e5/extract_compare.py --jobs 8
  python3 experiments/e5/extract_compare.py --jobs 8 --resume
  python3 experiments/e5/extract_compare.py --limit 12 --tag smoke
"""
import argparse
import csv
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments/e5"
OUT = ROOT / "results/raw/e5"
CORPUS = ROOT / "results/raw/e5/corpus.csv"
HASHES = ROOT / "results/raw/e5/text-hashes.csv"
PAIRS = ROOT / "results/raw/e5/pair-metrics.csv"
DIFFS = ROOT / "results/raw/e5/diff-snippets.csv"
TEXTS = OUT / "texts"
RUNMETA = OUT / "run-meta.json"
DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
SPDF = ROOT / "spdf/target/release/spdf"
PDFTOTEXT = Path("/usr/bin/pdftotext")
MUTOOL = Path(os.environ.get("MUTOOL", "mutool"))

EXTRACTORS = {
    "spdf": lambda p: [str(SPDF), "text", "--pdf", p, "--page", "1"],
    "poppler": lambda p: [str(PDFTOTEXT), "-f", "1", "-l", "1", "-enc", "UTF-8", p, "-"],
    # Control for Poppler's reading-order/table analysis: same engine, content-stream order.
    "poppler_raw": lambda p: [str(PDFTOTEXT), "-raw", "-f", "1", "-l", "1", "-enc", "UTF-8", p, "-"],
    "mupdf": lambda p: [str(MUTOOL), "draw", "-q", "-F", "txt", "-o", "-", p, "1"],
}
PAIR_LIST = [("spdf", "poppler"), ("spdf", "poppler_raw"), ("spdf", "mupdf"),
             ("poppler", "mupdf"), ("poppler_raw", "mupdf"), ("poppler", "poppler_raw")]

# Known mojibake D2 documents (C3 gate (c) claim_mismatch group): always keep raw text.
MOJIBAKE = [
    "d2-br-dioes-42642c205ff0",
    "d2-br-dioes-633cf320d120",
    "d2-br-dioes-add96c6743eb",
    "d2-br-dioes-b7810ca25607",
    "d2-br-dioes-f55cb7290deb",
]
MAX_STORED_TEXT_DOCS = 400
MAX_EDIT_CHARS = 200_000


# ---------------------------------------------------------------- basics
def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_text(s: str) -> str:
    return sha256_bytes(s.encode("utf-8"))


WS = re.compile(r"\s+")


def norm(s: str) -> str:
    """NFC + collapse runs of whitespace to one ASCII space + strip."""
    return WS.sub(" ", unicodedata.normalize("NFC", s)).strip()


def nospace(s: str) -> str:
    return WS.sub("", unicodedata.normalize("NFC", s))


def tokens(s: str) -> list:
    n = norm(s)
    return n.split(" ") if n else []


def lev(a: str, b: str) -> int:
    """Exact Levenshtein distance (Myers bit-parallel, 1999). O(len(a)*len(b)/word)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if len(a) > len(b):
        a, b = b, a
    m = len(a)
    mask = (1 << m) - 1
    peq = {}
    for i, ch in enumerate(a):
        peq[ch] = peq.get(ch, 0) | (1 << i)
    pv = mask
    mv = 0
    score = m
    high = 1 << (m - 1)
    for ch in b:
        eq = peq.get(ch, 0)
        xv = eq | mv
        xh = (((eq & pv) + pv) ^ pv) | eq
        ph = mv | (~(xh | pv) & mask)
        mh = pv & xh
        if ph & high:
            score += 1
        elif mh & high:
            score -= 1
        ph = ((ph << 1) | 1) & mask
        mh = (mh << 1) & mask
        pv = mh | (~(xv | ph) & mask)
        mv = ph & xv
    return score


def lev_naive(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def normdist(a: str, b: str) -> float:
    if not a and not b:
        return 0.0
    return lev(a, b) / max(len(a), len(b))


def char_delta(a: str, b: str, limit: int = 8) -> str:
    """Compact 'U+XXXX\u00d7n' list of characters present only in a (vs multiset of nospace)."""
    ca, cb = Counter(nospace(a)), Counter(nospace(b))
    only = ca - cb
    return ";".join(f"U+{ord(k):04X}x{v}" for k, v in only.most_common(limit))


def char_delta_n(a: str, b: str) -> int:
    return sum((Counter(nospace(a)) - Counter(nospace(b))).values())


def jaccard(ta: list, tb: list) -> float:
    sa, sb = set(ta), set(tb)
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


# ---------------------------------------------------------------- environment
def proc_meta():
    cpu = "unknown"
    for line in open("/proc/cpuinfo"):
        if line.startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    mem_kb = 0
    for line in open("/proc/meminfo"):
        if line.startswith("MemTotal:"):
            mem_kb = int(line.split()[1])
            break
    osrel = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            osrel[k] = v.strip('"')
    uname = os.uname()
    return {
        "host": uname.nodename,
        "cpu_model": cpu,
        "cores": os.cpu_count(),
        "ram_gb": round(mem_kb / 1024 / 1024),
        "os": f"{osrel.get('PRETTY_NAME', osrel.get('NAME', 'Linux'))} kernel {uname.release}",
    }


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def load_snapshot() -> dict:
    with open("/proc/loadavg") as f:
        la = f.read().split()[:3]
    heavy = []
    try:
        ps = subprocess.run(
            ["ps", "-eo", "pcpu,comm", "--sort=-pcpu", "--no-headers"],
            capture_output=True, text=True, timeout=10,
        ).stdout.splitlines()
        for line in ps[:6]:
            parts = line.strip().split(None, 1)
            if len(parts) == 2:
                heavy.append(f"{parts[1]}={parts[0]}%")
    except Exception:
        pass
    return {"loadavg_1_5_15": la, "top_cpu": heavy,
            "mem_available_gb": round(int(open("/proc/meminfo").read().split("MemAvailable:")[1].split()[0]) / 1024 / 1024)}


def tool_versions() -> str:
    def first_line(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            out = (r.stdout or "") + (r.stderr or "")
            return out.strip().splitlines()[0]
        except Exception:
            return "?"
    return "; ".join([
        "spdf-native (git %s)" % git_commit()[:12],
        first_line([str(PDFTOTEXT), "-v"]).strip(),
        first_line([str(MUTOOL), "-v"]).strip(),
        "python " + sys.version.split()[0],
    ])


# ---------------------------------------------------------------- corpus
def build_corpus() -> list:
    d1_acc = set()
    with open(ROOT / "results/raw/c3/gate-a-d1.csv") as f:
        for r in csv.DictReader(f):
            if "legacy-sha1" in r["config"] and r["accepted"] == "1":
                d1_acc.add(r["doc_id"])
    d1meta = {r["config_id"]: r for r in csv.DictReader(open(ROOT / "data/manifests/d1.csv"))}
    d2meta = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "data/manifests/d2.csv"))}
    in_scope = set()
    with open(ROOT / "results/raw/c3/gate-c-d2.csv") as f:
        for r in csv.DictReader(f):
            if r["in_scope_available"] == "1" and r["hash_policy"] == "legacy-sha1":
                in_scope.add(r["doc_id"])
    rows = []
    for doc_id in sorted(d1_acc):
        m = d1meta.get(doc_id)
        if not m:
            continue
        path = DATA / "d1" / f"{doc_id}.pdf"
        rows.append({
            "doc_id": doc_id, "split": "D1", "pdf_path": str(path),
            "pdf_sha256": m["file_sha256"], "bytes": m["file_bytes"],
            "producer": m["producer"], "fonts": m["fonts"], "compression": m["compression"],
            "updates": m["updates"], "in_scope": 1, "publisher": "",
        })
    for doc_id in sorted(in_scope):
        m = d2meta.get(doc_id)
        if not m:
            continue
        path = DATA / "d2" / f"{doc_id}.pdf"
        rows.append({
            "doc_id": doc_id, "split": "D2", "pdf_path": str(path),
            "pdf_sha256": m["sha256"], "bytes": m["bytes"],
            "producer": m["producer"], "fonts": m["fonts_embedded"],
            "compression": "", "updates": m["num_revisions"],
            "in_scope": 1, "publisher": m["publisher"],
        })
    return rows


# ---------------------------------------------------------------- extraction
def run_extractor(name: str, path: str, timeout: int):
    t0 = time.perf_counter()
    try:
        p = subprocess.run(EXTRACTORS[name](path), capture_output=True, timeout=timeout)
        wall = (time.perf_counter() - t0) * 1000
        return p.stdout, p.returncode, p.stderr[:400], wall
    except subprocess.TimeoutExpired:
        return b"", -9, b"timeout", (time.perf_counter() - t0) * 1000


def decode(raw: bytes):
    try:
        return raw.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), True


def common_prefix(a: str, b: str) -> int:
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[:mid] == b[:mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def common_suffix(a: str, b: str) -> int:
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[len(a) - mid:] == b[len(b) - mid:]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def snippets(a: str, b: str, limit_ops=3):
    """Up to 3 disagreement windows with context, in O(len) with C-speed substring search.

    Deliberately not difflib: page-1 texts reach >100 KB on D2 and SequenceMatcher is
    quadratic there. Windows are enough to drive the taxonomy.
    """
    out = []
    if a == b:
        return out
    p = common_prefix(a, b)
    s = common_suffix(a, b)

    def add(i, j, tag):
        out.append({
            "op": tag, "i1": i, "i2": min(len(a), i + 200), "j1": j, "j2": min(len(b), j + 200),
            "before": a[max(0, i - 60):i],
            "seg_a": a[i:i + 200], "seg_b": b[j:j + 200],
            "after": a[min(len(a), i + 200):min(len(a), i + 260)],
        })

    add(p, p, "diff-prefix")
    if len(out) < limit_ops and len(a) >= len(b):
        for k in range(1, 20):
            t = (len(a) * k) // 21
            w = a[t:t + 80]
            if w and b.find(w) < 0:
                add(t, min(max(0, len(b) - 1), (len(b) * t) // max(1, len(a))), "diff-middle")
                break
    if len(out) < limit_ops:
        add(max(0, len(a) - s - 200), max(0, len(b) - s - 200), "diff-suffix")
    return out


def process(doc: dict, timeout: int):
    """Return (hash_rows, pair_rows, diff_rows, texts, any_char_diff, statuses)."""
    raw = {}
    info = {}
    for name in EXTRACTORS:
        out, rc, err, wall = run_extractor(name, doc["pdf_path"], timeout)
        text, replaced = decode(out)
        n = norm(text)
        raw[name] = text
        info[name] = {
            "status": "ok" if rc == 0 and out else ("empty" if rc == 0 else "error"),
            "exit_code": rc, "wall_ms": round(wall, 2), "raw_bytes": len(out),
            "raw_sha256": sha256_bytes(out), "chars_raw": len(text),
            "chars_norm": len(n), "words_norm": len(tokens(text)),
            "decode_replaced": int(replaced), "norm_sha256": sha256_text(n),
            "stderr": err.decode("utf-8", "replace").replace("\n", " ")[:200],
        }
    hash_rows, pair_rows, diff_rows = [], [], []
    any_char = False
    for name in EXTRACTORS:
        hash_rows.append({**doc, **info[name], "extractor": name})
    for a, b in PAIR_LIST:
        na, nb = norm(raw[a]), norm(raw[b])
        ta, tb = tokens(raw[a]), tokens(raw[b])
        en = na == nb
        ea = nospace(raw[a]) == nospace(raw[b])
        cm = Counter(nospace(raw[a])) == Counter(nospace(raw[b]))
        edit_n = 0.0 if en else (normdist(na, nb) if max(len(na), len(nb)) <= MAX_EDIT_CHARS else float("nan"))
        edit_c = 0.0 if ea else (normdist(nospace(raw[a]), nospace(raw[b])) if max(len(na), len(nb)) <= MAX_EDIT_CHARS else float("nan"))
        if not ea:
            any_char = True
        pair = f"{a}:{b}"
        pair_rows.append({
            **doc, "pair": pair, "a_ok": info[a]["status"], "b_ok": info[b]["status"],
            "exact_norm": int(en), "exact_nospace": int(ea),
            "jaccard": round(jaccard(ta, tb), 6),
            "edit_norm": round(edit_n, 6), "edit_char": round(edit_c, 6),
            "len_norm_a": len(na), "len_norm_b": len(nb),
            "words_a": len(ta), "words_b": len(tb),
            "char_multiset_equal": int(cm),
            "chars_only_a": char_delta(raw[a], raw[b]),
            "chars_only_b": char_delta(raw[b], raw[a]),
            "n_chars_only_a": char_delta_n(raw[a], raw[b]),
            "n_chars_only_b": char_delta_n(raw[b], raw[a]),
        })
        if not en and doc["split"] == "D2":
            for s in snippets(na, nb):
                diff_rows.append({**doc, "pair": pair, **s})
    return hash_rows, pair_rows, diff_rows, raw, any_char


# ---------------------------------------------------------------- writer
META_FIELDS = ["timestamp", "git_commit", "host", "cpu_model", "cores", "ram_gb", "os",
               "toolchain_versions", "system", "concurrent_load", "experiment", "config",
               "repetition"]
# pdf_sha256/publisher/producer live in corpus.csv (one row per document), not per row here.
HASH_FIELDS = META_FIELDS + ["split", "doc_id", "extractor", "status", "exit_code", "wall_ms",
                             "raw_bytes", "raw_sha256", "chars_raw", "chars_norm", "words_norm",
                             "decode_replaced", "norm_sha256", "stderr"]
PAIR_FIELDS = META_FIELDS + ["split", "doc_id", "pair", "a_ok", "b_ok", "exact_norm",
                             "exact_nospace", "jaccard", "edit_norm", "edit_char", "len_norm_a",
                             "len_norm_b", "words_a", "words_b", "char_multiset_equal",
                             "chars_only_a", "chars_only_b", "n_chars_only_a", "n_chars_only_b"]
DIFF_FIELDS = META_FIELDS + ["split", "doc_id", "pair", "op", "i1", "i2", "j1", "j2",
                             "before", "seg_a", "seg_b", "after"]


def open_append(path: Path, fields):
    exists = path.exists() and path.stat().st_size > 0
    f = open(path, "a", newline="")
    w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
    if not exists:
        w.writeheader()
    return f, w


def main():
    global OUT, CORPUS, HASHES, PAIRS, DIFFS, TEXTS, RUNMETA
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--out-dir", default=None,
                    help="artifact directory (default results/raw/e5); use a scratch dir to "
                         "test regeneration without touching the packed tree")
    args = ap.parse_args()

    if args.out_dir:
        OUT = Path(args.out_dir)
    CORPUS = OUT / "corpus.csv"
    HASHES = OUT / "text-hashes.csv"
    PAIRS = OUT / "pair-metrics.csv"
    DIFFS = OUT / "diff-snippets.csv"
    TEXTS = OUT / "texts"
    RUNMETA = OUT / "run-meta.json"

    snap = load_snapshot()
    if snap["mem_available_gb"] < 16:
        sys.exit(f"refusing: MemAvailable {snap['mem_available_gb']} GiB < 16")
    meta = proc_meta()
    meta.update({
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_commit": git_commit(),
        "toolchain_versions": tool_versions(),
        "system": "spdf-native text --page 1 | pdftotext -f 1 -l 1 | mutool draw -F txt page 1",
        "concurrent_load": "1min=%s; %s; mem_available=%sGiB" % (
            snap["loadavg_1_5_15"][0], ",".join(snap["top_cpu"]), snap["mem_available_gb"]),
        "experiment": "e5-differential",
        "config": "page1-text" + (f"-{args.tag}" if args.tag else ""),
        "repetition": 1,
    })
    OUT.mkdir(parents=True, exist_ok=True)
    TEXTS.mkdir(parents=True, exist_ok=True)

    corpus = build_corpus()
    with open(CORPUS, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(corpus[0].keys()))
        w.writeheader()
        w.writerows(corpus)
    if args.limit:
        # deterministic smoke subset: first N of each split
        d1 = [d for d in corpus if d["split"] == "D1"][: args.limit // 2]
        d2 = [d for d in corpus if d["split"] == "D2"][: args.limit - len(d1)]
        corpus = d1 + d2

    done = set()
    if args.resume and HASHES.exists():
        with open(HASHES) as f:
            done = {r["doc_id"] for r in csv.DictReader(f)}
    todo = [d for d in corpus if d["doc_id"] not in done]
    print(f"corpus={len(corpus)} todo={len(todo)} jobs={args.jobs} mem={snap['mem_available_gb']}GiB", flush=True)

    fh, wh = open_append(HASHES, HASH_FIELDS)
    fp, wp = open_append(PAIRS, PAIR_FIELDS)
    fd, wd = open_append(DIFFS, DIFF_FIELDS)
    stored = 0
    t_start = time.perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = {ex.submit(process, d, args.timeout): d for d in todo}
            n_done = 0
            for fut in futs:
                doc = futs[fut]
                try:
                    hash_rows, pair_rows, diff_rows, raw, any_char = fut.result()
                except Exception as e:  # keep going; record as failure rows
                    print(f"FAIL {doc['doc_id']}: {e}", flush=True)
                    continue
                for hr in hash_rows:
                    wh.writerow({**meta, **hr})
                for pr in pair_rows:
                    wp.writerow({**meta, **pr})
                for dr in diff_rows:
                    wd.writerow({**meta, **dr})
                keep = any_char or doc["doc_id"] in MOJIBAKE or any(
                    hr["status"] != "ok" for hr in hash_rows)
                d2_budget = doc["split"] == "D2"
                if doc["doc_id"] in MOJIBAKE or (d2_budget and keep) or (
                        keep and stored < MAX_STORED_TEXT_DOCS):
                    for name, text in raw.items():
                        (TEXTS / f"{doc['doc_id']}__{name}.txt").write_text(text)
                    stored += 1
                n_done += 1
                if n_done % 64 == 0:
                    fh.flush(); fp.flush(); fd.flush()
                    el = time.perf_counter() - t_start
                    print(f"  {n_done}/{len(todo)} docs, {el:.1f}s", flush=True)
    finally:
        for f in (fh, fp, fd):
            f.close()

    end_snap = load_snapshot()
    meta_out = {
        "args": vars(args), "host": meta, "start_load": snap, "end_load": end_snap,
        "corpus_rows": len(corpus), "processed": len(todo),
        "texts_stored": stored, "elapsed_s": round(time.perf_counter() - t_start, 1),
        "pins": "experiments/e5/PINS.md",
    }
    RUNMETA.write_text(json.dumps(meta_out, indent=2) + "\n")
    print(f"done: {len(todo)} docs in {meta_out['elapsed_s']}s, texts stored={stored}", flush=True)


if __name__ == "__main__":
    main()
