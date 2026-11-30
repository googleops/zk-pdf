"""Summarise the genuine-D2 usability run."""
from __future__ import annotations

import csv
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLAIMS = ROOT / "results/raw/e7e/d2-claims.csv"
RAW = ROOT / "results/raw/e7e"
OUT_CSV = ROOT / "results/derived/e7e-d2-usability.csv"
OUT_MD = ROOT / "results/derived/e7e-d2-usability.md"

SYSTEMS = [
    ("zkpdf-upstream", "offset"),
    ("zkpdf-initiative", "offset"),
    ("projectzkm-zkpdf", "offset"),
    ("wisk", "offset"),
    ("kushmanmb", "offset"),
    ("ziren", "contains"),
    ("ultratokenizer", "coverage"),
]
CLASSES = ["accepted", "parse_failure", "signature_failure", "text_not_extracted",
           "invalid_cms", "unsigned_revision", "rejected", "timeout", "other"]


def load(path: Path) -> list[dict]:
    return list(csv.DictReader(open(path, encoding="utf-8")))


def weighted(rows: list[dict], claims: dict[str, dict], key: str) -> float:
    denom = sum(float(claims[r["doc_id"]][key] or 0) for r in rows)
    if not denom:
        return 0.0
    num = sum(float(claims[r["doc_id"]][key] or 0) * (r["accept"] == "True") for r in rows)
    return num / denom


def weighted_all(rows: list[dict], claims: dict[str, dict], key: str) -> float:
    denom = sum(float(r[key] or 0) for r in claims.values())
    if not denom:
        return 0.0
    num = sum(float(claims[r["doc_id"]][key] or 0) * (r["accept"] == "True") for r in rows)
    return num / denom


def main() -> None:
    claims = {r["doc_id"]: r for r in load(CLAIMS)}
    claim_ok = [r for r in claims.values() if r["claim_status"] == "ok"]
    claim_ok_ids = {r["doc_id"] for r in claim_ok}
    status_counts: dict[str, int] = {}
    for r in claims.values():
        status_counts[r["claim_status"]] = status_counts.get(r["claim_status"], 0) + 1
    zk_sig = sum(r["zk_signature_valid"] == "True" for r in claims.values())
    zk_extract = sum(r["zk_extract_ok"] == "True" for r in claims.values())
    zk_page1 = sum(int(r["zk_page0_bytes"]) > 0 for r in claims.values())

    recs = []
    for system, mode in SYSTEMS:
        path = RAW / f"{system}-d2.csv"
        if not path.exists():
            continue
        rows = load(path)
        subset = [r for r in rows if r["doc_id"] in claim_ok_ids]
        n = len(rows)
        accepted = sum(r["accept"] == "True" for r in rows)
        rec = {
            "system": system,
            "mode": mode,
            "n": n,
            "accept": accepted,
            "unweighted": round(accepted / n, 6) if n else 0,
            "publisher_weighted": round(weighted(rows, claims, "d2_weight_publisher"), 6),
            "country_weighted": round(weighted(rows, claims, "d2_weight_country"), 6),
            "claims_subset_n": len(subset),
            "claims_subset_accept": sum(r["accept"] == "True" for r in subset),
            "end_to_end_n": len(claims),
            "end_to_end_accept": accepted,
            "end_to_end_rate": round(accepted / len(claims), 6),
            "end_to_end_publisher_weighted": round(weighted_all(rows, claims, "d2_weight_publisher"), 6),
            "end_to_end_country_weighted": round(weighted_all(rows, claims, "d2_weight_country"), 6),
            "timeouts": sum(r["timeout"] == "True" for r in rows),
            "sig_valid_accepts": sum(r["accept"] == "True" and r["signature_valid"] == "True" for r in rows),
        }
        for cls in CLASSES:
            rec[cls] = sum(r["reject_class"] == cls for r in rows)
        runtimes = sorted(float(r["runtime_ms"]) for r in rows if r["timeout"] != "True")
        if runtimes:
            rec["median_ms"] = round(statistics.median(runtimes), 1)
            rec["p95_ms"] = round(runtimes[int(0.95 * (len(runtimes) - 1))], 1)
        else:
            rec["median_ms"] = rec["p95_ms"] = ""
        recs.append(rec)

    fields = ["system", "mode", "n", "accept", "unweighted", "publisher_weighted",
              "country_weighted", "claims_subset_n", "claims_subset_accept",
              "end_to_end_n", "end_to_end_accept", "end_to_end_rate",
              "end_to_end_publisher_weighted", "end_to_end_country_weighted",
              "timeouts", "sig_valid_accepts", "median_ms", "p95_ms"] + CLASSES
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(recs)

    lines = [
        "# E7e — genuine D2 usability baseline",
        "",
        f"171 unique D2 documents (198 manifest rows; 27 duplicate retrievals). "
        f"Page-1 claim construction: **{len(claim_ok)}/171** "
        f"(`{status_counts}`). zkPDF signature-valid {zk_sig}/171, extractor OK "
        f"{zk_extract}/171, non-empty page 1 {zk_page1}/171. No D2 file modified.",
        "",
        f"Text systems are evaluated on the {len(claim_ok)} documents with a common Poppler+zkPDF "
        f"page-1 token; ultratokenizer has no text claim, so it is run on all {len(claims)}.",
        "Accept = the system's own verdict; rates are pilot timings. `end-to-end` counts",
        "a document with no common page-1 claim as a failure (denominator 171).",
        "",
        "| System | n (claims) | accept | unweighted | publisher-weighted | country-weighted | end-to-end /171 | timeouts |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in recs:
        lines.append(
            f"| {r['system']} | {r['n']} | {r['accept']} | {100*r['unweighted']:.1f}% | "
            f"{100*r['publisher_weighted']:.1f}% | {100*r['country_weighted']:.1f}% | "
            f"{r['end_to_end_accept']}/{r['end_to_end_n']} ({100*r['end_to_end_rate']:.1f}%) | {r['timeouts']} |")
    lines += ["", "## Reject classes", "",
              "| System | " + " | ".join(CLASSES) + " |",
              "|---|" + "---:|" * len(CLASSES)]
    for r in recs:
        lines.append(f"| {r['system']} | " + " | ".join(str(r[c]) for c in CLASSES) + " |")
    lines += [
        "",
        "## Claim availability",
        "",
        "| status | n |", "|---|---:|",
    ]
    for status, count in sorted(status_counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {status} | {count} |")
    lines += [
        "",
        "`zkpdf_page1_empty` means zkPDF returned pages but page 1 text was empty; "
        "`zkpdf_extract_failed` includes parser and decompression errors and timeouts. "
        "This is itself a usability result: on more than half of D2, zkPDF cannot "
        "produce the page-1 text a verifier would need.",
        "",
        "Raw: `results/raw/e7e/<system>-d2.csv`, `d2-claims.csv`.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT_MD)


if __name__ == "__main__":
    main()
