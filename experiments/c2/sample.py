#!/usr/bin/env python3
"""Build the C2 stratified D1 sample (300 configs, every factor level covered).

Design
  Strata: producer x compression x key (3 x 2 x 4 = 24 strata, 135 configs each).
  Allocation: 12 configs per stratum, the 12 lowest SHA-256(seed|config_id) ranks;
              the 12 strata with the smallest draw bias get a 13th config, for 300 total.
  Every level of every factor (pages, producer, fonts, images, compression, key, updates) is
  checked after sampling; a deterministic repair swaps the member of the most over-represented
  level for the nearest-rank config carrying the missing level in the same stratum.

Seed is fixed (`--seed`, default 20261128) and the resulting manifest is committed. The script
does not touch the D1 worktree; it only reads its manifest.

Usage:
  python experiments/c2/sample.py            # writes data/manifests/c2-d1-sample.csv
  python experiments/c2/sample.py --check    # verify coverage only
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
MANIFEST = REPO / "data" / "manifests" / "d1.csv"
OUT = REPO / "data" / "manifests" / "c2-d1-sample.csv"
COVERAGE = REPO / "results" / "derived" / "c2-d1-sample-coverage.csv"

FACTORS = ["pages", "producer", "fonts", "images", "compression", "key", "updates"]
STRATA = ["producer", "compression", "key"]
LEVELS = {f: sorted({r[f] for r in csv.DictReader(open(MANIFEST, newline=""))},
                    key=lambda v: (len(v), v)) for f in FACTORS}
SEED = 20261128
N = 300


def rank(seed: int, config_id: str) -> str:
    return hashlib.sha256(f"{seed}|{config_id}".encode()).hexdigest()


def choose(seed: int = SEED) -> tuple[list[dict], dict]:
    rows = list(csv.DictReader(open(MANIFEST, newline="")))
    by_stratum: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        by_stratum[tuple(r[k] for k in STRATA)].append(r)
    for v in by_stratum.values():
        v.sort(key=lambda r: rank(seed, r["config_id"]))

    strata = sorted(by_stratum)
    base, extra = divmod(N, len(strata))
    # 13th member goes to the strata whose first `base` configs have the largest fraction of
    # configs left behind (deterministic, independent of run order).
    leftover = sorted(strata, key=lambda s: (-(len(by_stratum[s]) - base), str(s)))
    alloc = {s: base + (1 if s in set(leftover[:extra]) else 0) for s in strata}
    picked = [r for s in strata for r in by_stratum[s][: alloc[s]]]
    assert len(picked) == N, len(picked)

    # Coverage repair: for every missing (factor, level), take the nearest unused config with that
    # level and replace the "most redundant" selected config from the same stratum.
    selected = {r["config_id"] for r in picked}
    changes = []
    for f in FACTORS:
        for level in LEVELS[f]:
            if any(r[f] == level for r in picked):
                continue
            cand = next((r for r in rows if r["config_id"] not in selected and r[f] == level),
                        None)
            if cand is None:
                raise SystemExit(f"no unused config with {f}={level}")
            st = tuple(cand[k] for k in STRATA)
            # Drop the selected config in this stratum whose factor level is most over-represented.
            counts = Counter(r[f] for r in picked)
            same = [r for r in picked if tuple(r[k] for k in STRATA) == st]
            # keep the missing level's stratum balanced: drop a config whose level count is largest
            drop = max(same, key=lambda r: (counts[r[f]], rank(seed, r["config_id"])))
            picked[picked.index(drop)] = cand
            selected.discard(drop["config_id"])
            selected.add(cand["config_id"])
            changes.append({"replaced": drop["config_id"], "with": cand["config_id"],
                            "reason": f"coverage {f}={level}"})

    # Final coverage assertion.
    cov = {f: dict(sorted(Counter(r[f] for r in picked).items(), key=lambda kv: str(kv[0])))
           for f in FACTORS}
    for f in FACTORS:
        assert set(cov[f]) >= set(LEVELS[f]), (f, cov[f], LEVELS[f])

    picked.sort(key=lambda r: (r["producer"], r["compression"], r["key"], r["config_id"]))
    out = []
    for i, r in enumerate(picked):
        out.append({
            **r,
            "sample_seed": seed,
            "sample_stratum": "|".join(r[k] for k in STRATA),
            "sample_rank": i,
            "sample_method": "stratified producer|compression|key, 12-13/stratum, seeded SHA-256 rank, coverage repair",
        })
    meta = {"seed": seed, "n": len(out), "strata": { "|".join(s): alloc[s] for s in strata},
            "coverage": cov, "repairs": changes,
            "levels": {f: [str(v) for v in LEVELS[f]] for f in FACTORS}}
    return out, meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    rows, meta = choose(args.seed)
    if not args.check:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with open(OUT, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        COVERAGE.parent.mkdir(parents=True, exist_ok=True)
        with open(COVERAGE, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["factor", "level", "selected", "corpus"])
            corpus = {field: Counter(r[field] for r in csv.DictReader(open(MANIFEST, newline="")))
                      for field in FACTORS}
            for field in FACTORS:
                for level in [str(v) for v in LEVELS[field]]:
                    w.writerow([field, level, meta["coverage"][field].get(level, 0),
                                corpus[field][level]])
        (OUT.parent / "c2-d1-sample.json").write_text(json.dumps(meta, indent=1) + "\n")
        print(f"wrote {OUT.relative_to(REPO)} ({len(rows)} configs, seed {args.seed}, "
              f"{len(meta['repairs'])} coverage repairs)")
    print(json.dumps(meta["coverage"], indent=1))


if __name__ == "__main__":
    main()
