"""End-to-end D1 pipeline for a single config: render, post-process, update,
sign, validate and measure."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pikepdf
from pyhanko.pdf_utils.generic import DictionaryObject, pdf_name, pdf_string
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter

from . import fonts, render_fodt, render_html, render_latex, signing, stats
from .assets import ensure_assets
from .config import Config
from .content import build_content, groundtruth_record
from .layout import assert_page_contract

ENGINE = {
    "latex": "tectonic 0.17.0 (XeTeX 3.141592653-2.6-0.999995)",
    "libreoffice": "LibreOffice 25.8.7.3",
    "chromium": "Google Chrome for Testing 159.0.8154.6 (Playwright)",
}

MANIFEST_FIELDS = [
    "config_id",
    "seed",
    "pages",
    "producer",
    "fonts",
    "images",
    "compression",
    "key",
    "updates",
    "file_sha256",
    "file_bytes",
    "num_objects",
    "num_streams",
    "num_revisions",
    "signed_byterange_bytes",
    "content_stream_offset",
    "content_stream_compressed_bytes",
    "content_stream_inflated_bytes",
    "signature_valid",
]


def _fixed_datetime(seed: int) -> datetime:
    day = seed % 28 + 1
    month = (seed // 28) % 12 + 1
    return datetime(2024, month, day, tzinfo=timezone.utc)


def _fixed_date(seed: int) -> str:
    return _fixed_datetime(seed).strftime("%Y-%m-%d")


def _pdf_date(date: str) -> str:
    return "D:" + date.replace("-", "") + "000000+00'00'"


def _docinfo(content: dict, cfg: Config, date: str) -> DictionaryObject:
    return DictionaryObject(
        {
            pdf_name("/Title"): pdf_string(
                f"Official Academic Transcript {content['student_id']}"
            ),
            pdf_name("/Author"): pdf_string(content["student_name"]),
            pdf_name("/Subject"): pdf_string("D1 synthetic signed transcript"),
            pdf_name("/Creator"): pdf_string("d1-generator 1.0"),
            pdf_name("/Producer"): pdf_string(ENGINE[cfg.producer]),
            pdf_name("/CreationDate"): pdf_string(_pdf_date(date)),
            pdf_name("/ModDate"): pdf_string(_pdf_date(date)),
        }
    )


def _pikepdf_info(content: dict, cfg: Config, date: str) -> pikepdf.Dictionary:
    return pikepdf.Dictionary(
        {
            "/Title": f"Official Academic Transcript {content['student_id']}",
            "/Author": content["student_name"],
            "/Subject": "D1 synthetic signed transcript",
            "/Creator": "d1-generator 1.0",
            "/Producer": ENGINE[cfg.producer],
            "/CreationDate": _pdf_date(date),
            "/ModDate": _pdf_date(date),
        }
    )


def _apply_compression_and_metadata(
    src: Path, dst: Path, content: dict, cfg: Config
) -> None:
    date = _fixed_date(cfg.seed)
    with pikepdf.open(src) as pdf:
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
        # LibreOffice puts a nonstandard /DocChecksum in the trailer that
        # changes with its internal run timestamp; it carries no PDF
        # semantics and would make the file non-reproducible.
        if "/DocChecksum" in pdf.trailer:
            del pdf.trailer["/DocChecksum"]
        # Producers embed random /ID values (LaTeX/LibreOffice); pin both
        # halves from the config id so the saved document is reproducible.
        pdf.trailer["/ID"] = pikepdf.Array(
            [
                pikepdf.String(
                    hashlib.sha256(f"d1-doc-id1:{cfg.config_id}".encode()).digest()[:16]
                ),
                pikepdf.String(
                    hashlib.sha256(f"d1-doc-id2:{cfg.config_id}".encode()).digest()[:16]
                ),
            ]
        )
        pdf.docinfo = pdf.make_indirect(_pikepdf_info(content, cfg, date))
        flate = cfg.compression == "flate"
        kwargs = dict(
            compress_streams=flate,
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
            deterministic_id=True,
        )
        if not flate:
            kwargs["stream_decode_level"] = pikepdf.StreamDecodeLevel.all
        pdf.save(dst, **kwargs)


def _incremental_updates(src: Path, dst: Path, count: int, cfg: Config, content: dict) -> None:
    current = src
    date = _fixed_date(cfg.seed)
    for step in range(1, count + 1):
        target = dst if step == count else dst.with_name(f"{dst.stem}.step{step}{dst.suffix}")
        info = _docinfo(content, cfg, date)
        info[pdf_name("/Subject")] = pdf_string(f"Incremental update {step}")
        with open(current, "rb") as inf, open(target, "w+b") as outf:
            writer = signing.DeterministicMetaWriter(
                inf,
                deterministic_id2=signing.deterministic_id2(cfg.seed, "update", step),
            )
            writer.fixed_mod_date = _fixed_datetime(cfg.seed)
            writer.set_info(info)
            writer.update_root()
            writer.write(outf)
        if current != src:
            current.unlink()
        current = target


def _render(cfg: Config, content: dict, images: dict, workdir: Path) -> Path:
    out = workdir / "rendered.pdf"
    if cfg.producer == "latex":
        render_latex.render_latex(content, out, images, workdir / "latex")
    elif cfg.producer == "libreoffice":
        render_fodt.render_libreoffice(content, out, images, workdir / "lo")
    elif cfg.producer == "chromium":
        render_html.render_chromium(content, out, images, workdir / "chromium")
    else:
        raise ValueError(cfg.producer)
    with pikepdf.open(out) as pdf:
        actual = len(pdf.pages)
    if actual != cfg.pages:
        raise RuntimeError(f"rendered {actual} pages, expected {cfg.pages}")
    return out


def _apply_fonts(cfg: Config, rendered: Path, workdir: Path) -> Path:
    if cfg.fonts == "subset":
        fonts.check_native_subset(rendered)
        return rendered
    out = workdir / f"fonts-{cfg.fonts}.pdf"
    if cfg.fonts == "full":
        fonts.to_full(rendered, out)
    elif cfg.fonts == "std14":
        fonts.to_std14(rendered, out, workdir)
    else:
        raise ValueError(cfg.fonts)
    fonts.assert_font_mode(out, cfg.fonts)
    return out


def _check_compression(path: Path, expected: str) -> None:
    with pikepdf.open(path) as pdf:
        stream = stats.page_content_stream(pdf, 1)
        filter_name = str(stream.get("/Filter") or "")
    if expected == "none" and filter_name:
        raise AssertionError(f"content stream is compressed: {filter_name}")
    if expected == "flate" and "FlateDecode" not in filter_name:
        raise AssertionError(f"content stream is not Flate: {filter_name!r}")


def process_config(
    cfg: Config,
    out_dir: Path,
    pki_dir: Path,
    keep_workdir: bool = False,
) -> dict:
    """Run one config and return manifest + validation metadata."""
    assert_page_contract(build_content(cfg))  # cheap invariant, no rendering
    out_dir = Path(out_dir).resolve()
    pki_dir = Path(pki_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{cfg.config_id}.pdf"
    if final.exists() and final.stat().st_size > 0:
        # Existing output is re-validated, never trusted blindly.
        validation = signing.validate(final, pki_dir)
        if validation["signature_valid"]:
            return _finish(cfg, final, validation, cached=True)

    content = build_content(cfg)
    images = ensure_assets()
    workdir = Path(tempfile.mkdtemp(prefix=f"d1-{cfg.config_id}-", dir=out_dir))
    try:
        rendered = _render(cfg, content, images, workdir)
        processed = _apply_fonts(cfg, rendered, workdir)
        normalized = workdir / "normalized.pdf"
        _apply_compression_and_metadata(processed, normalized, content, cfg)
        updated = workdir / "updated.pdf"
        if cfg.updates:
            _incremental_updates(normalized, updated, cfg.updates, cfg, content)
        else:
            shutil.copyfile(normalized, updated)
        signed = workdir / "signed.pdf"
        signing.sign_pades(
            updated,
            signed,
            pki_dir,
            cfg.key_size,
            cfg.md_algorithm,
            signing_time=signing.deterministic_signing_time(cfg.seed),
        )
        validation = signing.validate(signed, pki_dir)
        if not validation["signature_valid"]:
            raise RuntimeError(f"signature invalid: {validation}")
        row = _finish(cfg, signed, validation)
        signed.replace(final)
        return row
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)


def _finish(cfg: Config, path: Path, validation: dict, cached: bool = False) -> dict:
    with pikepdf.open(path) as pdf:
        page_count = len(pdf.pages)
    if page_count != cfg.pages:
        raise RuntimeError(f"final PDF has {page_count} pages, expected {cfg.pages}")
    measured = stats.collect(path)
    expected_revisions = cfg.updates + 2  # original + k updates + signature
    if measured["num_revisions"] != expected_revisions:
        raise AssertionError(
            f"{measured['num_revisions']} revisions, expected {expected_revisions}"
        )
    _check_compression(path, cfg.compression)
    fonts.assert_font_mode(path, cfg.fonts)
    row = {
        "config_id": cfg.config_id,
        "seed": cfg.seed,
        "pages": cfg.pages,
        "producer": cfg.producer,
        "fonts": cfg.fonts,
        "images": cfg.images,
        "compression": cfg.compression,
        "key": cfg.key,
        "updates": cfg.updates,
        "file_sha256": measured["file_sha256"],
        "file_bytes": measured["file_bytes"],
        "num_objects": measured["num_objects"],
        "num_streams": measured["num_streams"],
        "num_revisions": measured["num_revisions"],
        "signed_byterange_bytes": measured["signed_byterange_bytes"],
        "content_stream_offset": measured["content_stream_offset"],
        "content_stream_compressed_bytes": measured["content_stream_compressed_bytes"],
        "content_stream_inflated_bytes": measured["content_stream_inflated_bytes"],
        "signature_valid": validation["signature_valid"],
    }
    row["_validation"] = validation
    row["_cached"] = cached
    return row


# ---------------------------------------------------------------------------
# Manifest / ground-truth writers


def read_done(manifest: Path) -> set[str]:
    if not manifest.exists():
        return set()
    done = set()
    with open(manifest, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("signature_valid") == "True":
                done.add(row["config_id"])
    return done


def append_manifest_row(manifest: Path, row: dict) -> None:
    manifest.parent.mkdir(parents=True, exist_ok=True)
    new = not manifest.exists()
    with open(manifest, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerow(row)


def append_groundtruth(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(
            json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n"
        )


def groundtruth_for(cfg: Config) -> dict:
    return groundtruth_record(cfg, build_content(cfg))


def run_metadata(command: str, started: datetime, rows: list[dict], errors: list[dict]) -> dict:
    import os
    import platform
    import subprocess

    def sh(cmd: str) -> str:
        try:
            return subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            return "UNKNOWN"

    cpu = ""
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    mem_kb = 0
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal:"):
            mem_kb = int(line.split()[1])
            break
    finished = datetime.now(timezone.utc)
    total_bytes = sum(int(r["file_bytes"]) for r in rows)
    return {
        "timestamp_start": started.isoformat(),
        "timestamp_end": finished.isoformat(),
        "duration_seconds": round((finished - started).total_seconds(), 3),
        "command": command,
        "git_commit": sh("git rev-parse HEAD"),
        "host": platform.node(),
        "cpu_model": cpu,
        "cores": os.cpu_count(),
        "ram_gb": round(mem_kb / (1024 * 1024), 1),
        "os": f"{platform.system()} {platform.release()}",
        "toolchain_versions": {
            "python": platform.python_version(),
            "tectonic": sh("~/.local/tectonic-env/bin/tectonic --version"),
            "libreoffice": sh("~/portable/lo/opt/libreoffice25.8/program/soffice --version | head -1"),
            "chromium": sh("~/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome --version"),
            "ghostscript": sh("gs --version"),
        },
        "configs": len(rows),
        "configs_ok": sum(1 for r in rows if r["signature_valid"]),
        "errors": len(errors),
        "total_file_bytes": total_bytes,
        "total_file_mib": round(total_bytes / (1024 * 1024), 3),
        "per_producer": _counts(rows, "producer"),
        "per_fonts": _counts(rows, "fonts"),
        "per_compression": _counts(rows, "compression"),
    }


def _counts(rows: list[dict], field: str) -> dict:
    out: dict[str, int] = {}
    for row in rows:
        out[str(row[field])] = out.get(str(row[field]), 0) + 1
    return out
