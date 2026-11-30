"""D2 structural preconditions for the ISA-1zz attack (no PDFs are modified).

The attack in E7d works only when zkPDF's linear object scan reaches the
appended page object. zkPDF breaks that scan at the first literal ``xref`` or
``trailer`` token (extractor/src/lib.rs:385-387), so a signed file whose xref
chain is entirely xref streams has the precondition; any classic xref revision
does not. This script reads each D2 file, follows the /Prev chain, and records
only structural facts. It never writes a modified PDF.
"""
from __future__ import annotations

import csv
import io
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/manifests/d2.csv"
FILES = Path(os.environ.get("D2_FILES", "zk-data/d2"))
OUT_RAW = ROOT / "results/raw/e7d/d2-preconditions.csv"
OUT_CSV = ROOT / "results/derived/e7d-d2-prevalence.csv"
OUT_MD = ROOT / "results/derived/e7d-d2-prevalence.md"

SUPPORTED_SIG = {"rsassa_pkcs1v15", "sha1_rsa", "sha256_rsa", "sha384_rsa", "sha512_rsa"}
SUPPORTED_HASH = {"sha1", "sha256", "sha384", "sha512"}


def last_startxref(raw: bytes) -> int | None:
    matches = list(re.finditer(rb"startxref\s+(\d+)", raw))
    return int(matches[-1].group(1)) if matches else None


def revision_kind(raw: bytes, offset: int) -> tuple[str, int | None]:
    """Return (kind, /Prev offset) for the xref section at *offset*."""
    if raw[offset:offset + 4] == b"xref":
        trailer = raw.find(b"trailer", offset)
        chunk = raw[trailer:trailer + 8192] if trailer >= 0 else b""
        prev = re.search(rb"/Prev\s+(\d+)", chunk)
        return "classic", int(prev.group(1)) if prev else None
    header = re.match(rb"\s*(\d+)\s+(\d+)\s+obj\b", raw[offset:offset + 64])
    if not header:
        return "unknown", None
    start = offset + header.start()
    stream = raw.find(b"stream", start)
    if stream < 0:
        return "unknown", None
    dictionary = raw[start:stream]
    if b"/Type /XRef" not in dictionary and b"/Type/XRef" not in dictionary:
        return "unknown", None
    prev = re.search(rb"/Prev\s+(\d+)", dictionary)
    return "stream", int(prev.group(1)) if prev else None


def revision_chain(raw: bytes) -> list[str]:
    offset = last_startxref(raw)
    kinds: list[str] = []
    seen: set[int] = set()
    while offset is not None and offset not in seen:
        seen.add(offset)
        kind, prev = revision_kind(raw, offset)
        kinds.append(kind)
        if kind == "unknown":
            break
        offset = prev
    return kinds


def objstm_page(pdf, page_num: int) -> tuple[bool, str]:
    try:
        import pikepdf
    except Exception:
        return False, ""
    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Stream):
            continue
        if str(obj.get("/Type") or "") != "/ObjStm":
            continue
        try:
            data = obj.read_bytes()
            count = int(obj.get("/N"))
            first = int(obj.get("/First"))
        except Exception:
            continue
        parts = data[:first].split()
        for index in range(min(count, len(parts) // 2)):
            if int(parts[2 * index]) == page_num:
                return True, str(obj.get("/Filter") or "")
    return False, ""


def analyse(row: dict) -> dict:
    import pikepdf

    out = {
        "doc_id": row["doc_id"],
        "publisher": row.get("publisher", ""),
        "country": row.get("country", ""),
        "pdf_version": row.get("pdf_version", ""),
        "producer": row.get("producer", ""),
        "num_revisions_manifest": row.get("num_revisions", ""),
        "num_signatures": row.get("num_signatures", ""),
        "sig_alg": row.get("sig_alg", ""),
        "hash_alg": row.get("hash_alg", ""),
        "key_bits": row.get("key_bits", ""),
        "d2_weight_publisher": row.get("d2_weight_publisher", "0"),
        "d2_weight_country": row.get("d2_weight_country", "0"),
    }
    path = FILES / f"{row['doc_id']}.pdf"
    try:
        raw = path.read_bytes()
    except Exception as exc:
        out.update(parse_ok=False, isa_precondition_met=False, reason=f"unreadable:{exc}")
        return out
    kinds = revision_chain(raw)
    out["num_revisions_computed"] = len(kinds)
    out["revision_types"] = ",".join(kinds)
    out["classic_xref_any"] = any(k == "classic" for k in kinds)
    out["classic_trailer_token"] = bool(re.search(rb"(?m)^trailer\b", raw))
    out["classic_xref_token"] = bool(re.search(rb"(?m)^xref\s*$", raw))
    out["xref_stream_objects"] = raw.count(b"/Type /XRef") + raw.count(b"/Type/XRef")
    out["objstm_objects"] = raw.count(b"/ObjStm")
    out["linearized"] = b"/Linearized" in raw

    reason = ""
    parse_ok = False
    encrypted = False
    pages = 0
    page_num = ""
    in_objstm = False
    objstm_filter = ""
    try:
        with pikepdf.open(io.BytesIO(raw)) as pdf:
            parse_ok = True
            encrypted = bool(pdf.is_encrypted)
            pages = len(pdf.pages)
            if pages:
                pg = pdf.pages[0]
                page_num = pg.objgen[0]
                in_objstm, objstm_filter = objstm_page(pdf, page_num)
    except Exception as exc:
        reason = f"pikepdf:{type(exc).__name__}"
    out.update(
        parse_ok=parse_ok,
        encrypted=encrypted,
        pages=pages,
        page_obj=page_num,
        page_in_objstm=in_objstm,
        page_objstm_filter=objstm_filter,
    )

    checks = [
        ("no_pdf_parse", parse_ok),
        ("encrypted", not encrypted),
        ("no_pages", pages > 0),
        ("no_xref_chain", bool(kinds) and "unknown" not in kinds),
        ("classic_xref_revision", not any(k == "classic" for k in kinds)),
        ("unsupported_sig", row.get("sig_alg", "") in SUPPORTED_SIG),
        ("unsupported_hash", row.get("hash_alg", "") in SUPPORTED_HASH),
        ("no_signature", int(row.get("num_signatures") or 0) >= 1),
    ]
    for name, ok in checks:
        if not ok:
            reason = name
            break
    out["isa_precondition_met"] = reason == ""
    out["reason"] = reason
    return out


def weighted(rows: list[dict], key: str, field: str) -> float:
    denom = sum(float(r[key] or 0) for r in rows)
    if not denom:
        return 0.0
    return sum(float(r[key] or 0) * (1 if r[field] else 0) for r in rows) / denom


def main() -> None:
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    analysed = [analyse(r) for r in rows]
    OUT_RAW.parent.mkdir(parents=True, exist_ok=True)
    fields = list(analysed[0])
    with open(OUT_RAW, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(analysed)

    n = len(analysed)
    met = sum(r["isa_precondition_met"] for r in analysed)
    wp = weighted(analysed, "d2_weight_publisher", "isa_precondition_met")
    wc = weighted(analysed, "d2_weight_country", "isa_precondition_met")
    reasons: dict[str, int] = {}
    for r in analysed:
        if not r["isa_precondition_met"]:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1

    def group(field: str) -> list[tuple[str, int, int, float, float]]:
        out = []
        keys = sorted({str(r[field]) for r in analysed})
        for key in keys:
            rs = [r for r in analysed if str(r[field]) == key]
            m = sum(r["isa_precondition_met"] for r in rs)
            out.append((key, len(rs), m,
                        weighted(rs, "d2_weight_publisher", "isa_precondition_met"),
                        weighted(rs, "d2_weight_country", "isa_precondition_met")))
        return out

    lines = [
        "# E7d — D2 ISA-1zz structural prevalence",
        "",
        f"Documents: {n}. No D2 file was modified. Precondition: zkPDF's linear scan",
        "must not hit a classic `xref`/`trailer` token before the appended page",
        "object, i.e. every revision in the `/Prev` chain is an xref stream; the",
        "document is unencrypted, has a supported RSA hash, and a page object.",
        "",
        "| Measure | Met | Fraction |",
        "|---|---:|---:|",
        f"| Unweighted | {met}/{n} | {100*met/n:.1f}% |",
        f"| Publisher-weighted (`d2_weight_publisher`) | — | {100*wp:.1f}% |",
        f"| Country-weighted (`d2_weight_country`) | — | {100*wc:.1f}% |",
        "",
        "## By xref family",
        "",
        "| xref family | n | met | unweighted | publisher-weighted | country-weighted |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for family, rs in [
        ("all xref streams", [r for r in analysed if r["revision_types"] and set(r["revision_types"].split(",")) == {"stream"}]),
        ("any classic", [r for r in analysed if "classic" in r["revision_types"].split(",")]),
        ("unknown/parse", [r for r in analysed if "unknown" in r["revision_types"].split(",") or not r["parse_ok"]]),
    ]:
        m = sum(r["isa_precondition_met"] for r in rs)
        lines.append(
            f"| {family} | {len(rs)} | {m} | {100*m/len(rs) if rs else 0:.1f}% | "
            f"{100*weighted(rs,'d2_weight_publisher','isa_precondition_met'):.1f}% | "
            f"{100*weighted(rs,'d2_weight_country','isa_precondition_met'):.1f}% |")
    lines += ["", "## By revision count", "",
              "| computed revisions | n | met | unweighted |",
              "|---:|---:|---:|---:|"]
    for key, count, m, _, _ in group("num_revisions_computed"):
        lines.append(f"| {key} | {count} | {m} | {100*m/count:.1f}% |")
    lines += ["", "## By page object location", "",
              "| page object in ObjStm | n | met | unweighted |",
              "|---|---:|---:|---:|"]
    for key, count, m, _, _ in group("page_in_objstm"):
        lines.append(f"| {key} | {count} | {m} | {100*m/count:.1f}% |")
    lines += ["", "## Rejection reasons", "",
              "| reason | n |", "|---|---:|"]
    for key, count in sorted(reasons.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {key} | {count} |")
    lines += ["", "Raw rows: `results/raw/e7d/d2-preconditions.csv`. "
              "Weights are normalised by their observed sum (publisher sum 10, country sum 5)."]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group", "key", "n", "met", "unweighted", "publisher_weighted", "country_weighted"])
        w.writerow(["all", "all", n, met, round(met / n, 6), round(wp, 6), round(wc, 6)])
        for field in ("revision_types", "num_revisions_computed", "page_in_objstm",
                      "sig_alg", "hash_alg", "publisher"):
            for key, count, m, p, c in group(field):
                w.writerow([field, key, count, m, round(m / count, 6), round(p, 6), round(c, 6)])
        for key, count in sorted(reasons.items()):
            w.writerow(["reason", key, count, 0, 0, 0, 0])
    print(OUT_MD)


if __name__ == "__main__":
    main()
