"""End-to-end factor correctness on a small matrix (produces real PDFs)."""

from __future__ import annotations

import pikepdf
import pytest

from d1 import fonts, pipeline, signing, stats
from d1.config import DEFAULT_PKI, Config

CASES = [
    Config(2, "latex", "std14", 1, "none", "rsa2048-sha1", 1),
    Config(2, "libreoffice", "subset", 5, "flate", "rsa4096-sha256", 3),
    Config(2, "chromium", "full", 1, "flate", "rsa3072-sha256", 0),
]


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("d1-factor")
    signing.ensure_pki(DEFAULT_PKI)
    rows = {}
    for cfg in CASES:
        rows[cfg.config_id] = pipeline.process_config(cfg, out, DEFAULT_PKI)
    return out, rows


def _image_count(pdf: pikepdf.Pdf) -> int:
    seen = set()
    for page in pdf.pages:
        resources = page.get("/Resources") or {}
        xobjects = resources.get("/XObject") or {}
        for _, obj in xobjects.items():
            if str(obj.get("/Subtype") or "") == "/Image":
                seen.add(tuple(obj.objgen))
    return len(seen)


@pytest.mark.parametrize("cfg", CASES, ids=[c.config_id for c in CASES])
def test_manifest_and_structure(generated, cfg):
    out, rows = generated
    row = rows[cfg.config_id]
    assert set(row).issuperset(set(pipeline.MANIFEST_FIELDS))
    assert row["signature_valid"] is True
    final = out / f"{cfg.config_id}.pdf"
    assert final.exists()

    with pikepdf.open(final) as pdf:
        assert len(pdf.pages) == cfg.pages
        assert str(pdf.docinfo.get("/Producer")).startswith(pipeline.ENGINE[cfg.producer])
        assert _image_count(pdf) == cfg.images
        assert fonts.font_mode(pdf) == cfg.fonts
        stream = stats.page_content_stream(pdf, 1)
        filter_name = str(stream.get("/Filter") or "")
        raw = stream.read_raw_bytes()

    if cfg.compression == "none":
        assert filter_name == ""
    else:
        assert "FlateDecode" in filter_name

    with open(final, "rb") as f:
        data = f.read()
    offset = row["content_stream_offset"]
    assert data[offset:offset + len(raw)] == raw
    assert row["content_stream_compressed_bytes"] == len(raw)
    assert row["content_stream_inflated_bytes"] >= len(raw)
    assert row["num_revisions"] == cfg.updates + 2
    assert row["signed_byterange_bytes"] > 0
    assert row["file_bytes"] == len(data)
    assert len(row["file_sha256"]) == 64

    validation = signing.validate(final, DEFAULT_PKI)
    assert validation["signature_valid"] is True
    assert validation["md_algorithm"] == cfg.md_algorithm
