"""D2 structural preconditions for SWA-2z (and the other accepted variants)."""
from __future__ import annotations

import csv
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/manifests/d2.csv"
FILES = Path(os.environ.get("D2_FILES", "zk-data/d2"))
CLAIMS = ROOT / "results/raw/e7e/d2-claims.csv"
E7D = ROOT / "results/raw/e7d/d2-preconditions.csv"
OUT_RAW = ROOT / "results/raw/e7e/d2-variant-preconditions.csv"
OUT_CSV = ROOT / "results/derived/e7e-d2-variant-prevalence.csv"
OUT_MD = ROOT / "results/derived/e7e-d2-variant-prevalence.md"

SUPPORTED_SIG = {"rsassa_pkcs1v15", "sha1_rsa", "sha256_rsa", "sha384_rsa", "sha512_rsa"}
SUPPORTED_HASH = {"sha1", "sha256", "sha384", "sha512"}


def first_byterange(raw: bytes) -> tuple[int, int, int, int] | None:
    match = re.search(
        rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]", raw
    )
    return tuple(int(x) for x in match.groups()) if match else None


def truth(value) -> bool:
    return value is True or value == "True"


def weighted(rows: list[dict], key: str, field: str) -> float:
    denom = sum(float(r[key] or 0) for r in rows)
    return (sum(float(r[key] or 0) * truth(r[field]) for r in rows) / denom) if denom else 0.0


def main() -> None:
    manifest_rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    manifest = {r["doc_id"]: r for r in manifest_rows}
    claims = {r["doc_id"]: r for r in csv.DictReader(open(CLAIMS, encoding="utf-8"))}
    e7d = {r["doc_id"]: r for r in csv.DictReader(open(E7D, encoding="utf-8"))}
    rows = []
    for doc_id, meta in manifest.items():
        raw = (FILES / f"{doc_id}.pdf").read_bytes()
        br = first_byterange(raw)
        has_contents = bool(re.search(rb"/Contents\s*<", raw))
        claim = claims[doc_id]
        old = e7d[doc_id]
        a, b, c, d = br if br else (0, 0, 0, 0)
        br_valid = bool(br) and a == 0 and 0 < b <= c <= len(raw) and c + d <= len(raw)
        sig_supported = (
            meta["sig_alg"] in SUPPORTED_SIG and meta["hash_alg"] in SUPPORTED_HASH
        )
        structural = (
            bool(br) and has_contents and br_valid and sig_supported
            and old["encrypted"] == "False" and int(meta["pages"] or 0) > 0
        )
        zk_met = structural and claim["zk_signature_valid"] == "True"
        rows.append({
            "doc_id": doc_id,
            "publisher": meta["publisher"],
            "country": meta["country"],
            "d2_weight_publisher": meta["d2_weight_publisher"],
            "d2_weight_country": meta["d2_weight_country"],
            "sig_subfilter": meta["sig_subfilter"],
            "sig_alg": meta["sig_alg"],
            "hash_alg": meta["hash_alg"],
            "key_bits": meta["key_bits"],
            "num_signatures": meta["num_signatures"],
            "byterange_covers_file": meta["byterange_covers_file"],
            "post_signature_content": meta["post_signature_content"],
            "encrypted": old["encrypted"],
            "pages": meta["pages"],
            "byterange": " ".join(map(str, br)) if br else "",
            "byterange_start_zero": bool(br) and a == 0,
            "byterange_valid": br_valid,
            "has_contents": has_contents,
            "sig_supported": sig_supported,
            "zkpdf_signature_valid": claim["zk_signature_valid"],
            "swa2z_structural": structural,
            "swa2z_zkpdf_met": zk_met,
            "usf_structural": bool(br) and has_contents,
            "shadow_workflow_dependent": True,
            "isa_precondition_met": old["isa_precondition_met"] == "True",
        })

    OUT_RAW.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_RAW, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    n = len(rows)
    duplicate_rows = len(manifest_rows) - n
    swa = sum(r["swa2z_structural"] for r in rows)
    swa_zk = sum(r["swa2z_zkpdf_met"] for r in rows)
    usf = sum(r["usf_structural"] for r in rows)
    isa = sum(r["isa_precondition_met"] == "True" for r in rows)
    zk_sig = sum(r["zkpdf_signature_valid"] == "True" for r in rows)

    lines = [
        "# E7e — D2 structural prevalence for accepted variants",
        "",
        f"{n} unique genuine D2 documents ({len(manifest_rows)} manifest rows; "
        f"{duplicate_rows} duplicate retrievals), read-only; no attacked copies. `structural` is",
        "format availability; `zkpdf_met` additionally requires zkPDF to verify the",
        "genuine signature (measured in the usability run).",
        "",
        "| Variant / predicate | n | unweighted | publisher-weighted | country-weighted |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, field in [
        ("SWA-2z structural", "swa2z_structural"),
        ("SWA-2z + zkPDF signature valid", "swa2z_zkpdf_met"),
        ("USF structural (tokens removable)", "usf_structural"),
        ("ISA-1zz (E7d)", "isa_precondition_met"),
        ("zkPDF genuine signature valid", "zkpdf_signature_valid"),
    ]:
        count = sum(truth(r[field]) for r in rows)
        wp = weighted(rows, "d2_weight_publisher", field)
        wc = weighted(rows, "d2_weight_country", field)
        lines.append(f"| {label} | {count}/{n} | {100*count/n:.1f}% | {100*wp:.1f}% | {100*wc:.1f}% |")
    lines += [
        "",
        "## SWA-2z by signature profile",
        "",
        "| group | n | structural | zkPDF-met |",
        "|---|---:|---:|---:|",
    ]
    for field in ("sig_subfilter", "hash_alg", "num_signatures", "post_signature_content"):
        for key in sorted({str(r[field]) for r in rows}):
            rs = [r for r in rows if str(r[field]) == key]
            s = sum(r["swa2z_structural"] for r in rs)
            z = sum(r["swa2z_zkpdf_met"] for r in rs)
            lines.append(f"| {field}={key} | {len(rs)} | {s}/{len(rs)} | {z}/{len(rs)} |")
    lines += [
        "",
        "## Other accepted variants",
        "",
        "| Variant | Basis | D2 prevalence |",
        "|---|---|---|",
        "| SWA-2z | file-level: valid signature + ByteRange + `/Contents`; original xref type irrelevant | see table |",
        f"| USF-1/2 | file-level: `/ByteRange` and `/Contents` present ({usf}/{n}) but **no system accepted any USF item** | 0 impact |",
        "| SH-H1 / SH-R1 | **pre-signing** workflow: attacker supplies the unsigned document; prevalence depends on the workflow, not on D2 files | not a file property |",
        f"| ISA-1/ISA-1z/ISA-1zz | xref-stream signed revision required (E7d) | {isa}/{n} |",
        "",
        "Weighted fractions normalise by the observed weight sums (publisher 10, country 5).",
        "",
        "Raw: `results/raw/e7e/d2-variant-preconditions.csv`.",
    ]
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["group", "key", "n", "met", "unweighted", "publisher_weighted", "country_weighted"])
        for label, field in [
            ("swa2z_structural", "swa2z_structural"),
            ("swa2z_zkpdf_met", "swa2z_zkpdf_met"),
            ("usf_structural", "usf_structural"),
            ("isa_precondition_met", "isa_precondition_met"),
        ]:
            count = sum(truth(r[field]) for r in rows)
            writer.writerow([label, "all", n, count, round(count / n, 6),
                             round(weighted(rows, "d2_weight_publisher", field), 6),
                             round(weighted(rows, "d2_weight_country", field), 6)])
    print(OUT_MD)


if __name__ == "__main__":
    main()
