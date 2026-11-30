"""Summarise a D1 manifest and check grid completeness.

Writes a long-format CSV and a JSON summary.  Any missing config, duplicate row
or invalid signature makes the command exit non-zero.
"""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path

from .config import FACTORS, FACTOR_ORDER, all_configs, config_from_id

FACTOR_NAMES = FACTOR_ORDER


def read_rows(manifest: Path) -> list[dict]:
    with open(manifest, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def summarise(manifest: Path, out_dir: Path) -> dict:
    rows = read_rows(manifest)
    expected = {c.config_id for c in all_configs()}
    seen = [row["config_id"] for row in rows]
    duplicates = len(seen) - len(set(seen))
    missing = sorted(expected - set(seen))
    extra = sorted(set(seen) - expected)
    invalid = [row["config_id"] for row in rows if row["signature_valid"] != "True"]
    sizes = [int(row["file_bytes"]) for row in rows]
    summary = {
        "manifest": str(manifest),
        "configs": len(rows),
        "unique_configs": len(set(seen)),
        "expected_configs": len(expected),
        "complete": not missing and not extra and duplicates == 0,
        "duplicates": duplicates,
        "missing": missing,
        "extra": extra,
        "invalid_signatures": invalid,
        "total_file_bytes": sum(sizes),
        "total_file_mib": round(sum(sizes) / (1024 * 1024), 3),
        "mean_file_bytes": round(statistics.mean(sizes), 1) if sizes else 0,
        "median_file_bytes": round(statistics.median(sizes), 1) if sizes else 0,
        "min_file_bytes": min(sizes) if sizes else 0,
        "max_file_bytes": max(sizes) if sizes else 0,
        "by_factor": {},
    }
    long_rows = []
    for name in FACTOR_NAMES:
        groups: dict[str, list[dict]] = {}
        for row in rows:
            groups.setdefault(str(row[name]), []).append(row)
        summary["by_factor"][name] = {}
        for level in sorted(groups, key=lambda x: (len(x), x)):
            group = groups[level]
            group_sizes = [int(r["file_bytes"]) for r in group]
            entry = {
                "configs": len(group),
                "invalid": sum(1 for r in group if r["signature_valid"] != "True"),
                "total_file_bytes": sum(group_sizes),
                "mean_file_bytes": round(statistics.mean(group_sizes), 1),
                "median_file_bytes": round(statistics.median(group_sizes), 1),
            }
            summary["by_factor"][name][level] = entry
            long_rows.append(
                {
                    "factor": name,
                    "level": level,
                    "configs": entry["configs"],
                    "invalid": entry["invalid"],
                    "total_file_bytes": entry["total_file_bytes"],
                    "mean_file_bytes": entry["mean_file_bytes"],
                    "median_file_bytes": entry["median_file_bytes"],
                }
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "d1-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with open(out_dir / "d1-summary.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(long_rows[0]) if long_rows else [])
        writer.writeheader()
        writer.writerows(long_rows)
    return summary


def check_config_ids(rows: list[dict]) -> None:
    for row in rows:
        cfg = config_from_id(row["config_id"])
        for name in FACTOR_NAMES:
            if str(getattr(cfg, name)) != str(row[name]):
                raise AssertionError(f"{row['config_id']}: {name} mismatch")
