"""Independent re-verification of a generated manifest against the PDFs."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pikepdf

from . import fonts, signing, stats
from .config import Config, config_from_id


def _image_count(pdf: pikepdf.Pdf) -> int:
    seen = set()
    for page in pdf.pages:
        resources = page.get("/Resources") or {}
        xobjects = resources.get("/XObject") or {}
        for _, obj in xobjects.items():
            if str(obj.get("/Subtype") or "") == "/Image":
                seen.add(tuple(obj.objgen))
    return len(seen)


def verify_one(row: dict, pdf_dir: Path, pki_dir: Path) -> list[str]:
    cfg: Config = config_from_id(row["config_id"])
    path = pdf_dir / f"{cfg.config_id}.pdf"
    errors: list[str] = []
    if not path.exists():
        return [f"missing {path.name}"]
    if stats.sha256_file(path) != row["file_sha256"]:
        errors.append("sha256 mismatch")
    if path.stat().st_size != int(row["file_bytes"]):
        errors.append("file_bytes mismatch")
    try:
        validation = signing.validate(path, pki_dir)
        if not validation["signature_valid"]:
            errors.append(f"signature invalid: {validation['summary']}")
        if validation["md_algorithm"] != cfg.md_algorithm:
            errors.append(f"md {validation['md_algorithm']} != {cfg.md_algorithm}")
    except Exception as exc:
        errors.append(f"validation error: {exc}")
    with pikepdf.open(path) as pdf:
        if len(pdf.pages) != cfg.pages:
            errors.append(f"pages {len(pdf.pages)} != {cfg.pages}")
        if fonts.font_mode(pdf) != cfg.fonts:
            errors.append(f"font mode != {cfg.fonts}")
        if _image_count(pdf) != cfg.images:
            errors.append(f"images != {cfg.images}")
        stream = stats.page_content_stream(pdf, 1)
        filter_name = str(stream.get("/Filter") or "")
        raw = stream.read_raw_bytes()
    if cfg.compression == "none" and filter_name:
        errors.append(f"unexpected filter {filter_name}")
    if cfg.compression == "flate" and "FlateDecode" not in filter_name:
        errors.append(f"missing Flate: {filter_name!r}")
    with open(path, "rb") as f:
        data = f.read()
    offset = int(row["content_stream_offset"])
    if data[offset:offset + len(raw)] != raw:
        errors.append("content stream offset does not point at stream data")
    if int(row["content_stream_compressed_bytes"]) != len(raw):
        errors.append("compressed size mismatch")
    if data.count(b"startxref") != cfg.updates + 2:
        errors.append("revision count mismatch")
    return errors


def verify_manifest(
    manifest_rows: list[dict], pdf_dir: Path, pki_dir: Path, workers: int = 16
) -> dict:
    errors: dict[str, list[str]] = {}
    checked = 0
    if workers <= 1:
        for row in manifest_rows:
            problems = verify_one(row, pdf_dir, pki_dir)
            checked += 1
            if problems:
                errors[row["config_id"]] = problems
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(verify_one, row, pdf_dir, pki_dir): row["config_id"]
                for row in manifest_rows
            }
            for future in as_completed(futures):
                config_id = futures[future]
                checked += 1
                try:
                    problems = future.result()
                except Exception as exc:
                    problems = [f"exception: {exc}"]
                if problems:
                    errors[config_id] = problems
    return {"checked": checked, "errors": errors, "ok": checked - len(errors)}
