"""PAdES signing and validation for all four key/hash combinations."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest

from d1 import pipeline, signing
from d1.config import DEFAULT_PKI, Config


def test_generation_bytes_are_deterministic(tmp_path):
    signing.ensure_pki(DEFAULT_PKI)
    cfg = Config(2, "chromium", "subset", 0, "flate", "rsa2048-sha256", 1)
    first = pipeline.process_config(cfg, tmp_path / "first", DEFAULT_PKI)
    second = pipeline.process_config(cfg, tmp_path / "second", DEFAULT_PKI)
    assert first["signature_valid"] is True
    assert first["file_sha256"] == second["file_sha256"]
    assert first["file_bytes"] == second["file_bytes"]


@pytest.mark.parametrize("key", [k for k in ("rsa2048-sha256", "rsa3072-sha256", "rsa4096-sha256", "rsa2048-sha1")])
def test_every_key_and_hash_validates(tmp_path, key):
    signing.ensure_pki(DEFAULT_PKI)
    cfg = Config(1, "chromium", "subset", 0, "flate", key, 0)
    row = pipeline.process_config(cfg, tmp_path, DEFAULT_PKI)
    assert row["signature_valid"] is True
    assert row["_validation"]["md_algorithm"] == cfg.md_algorithm
    with pikepdf.open(tmp_path / f"{cfg.config_id}.pdf") as pdf:
        sig = pdf.Root["/AcroForm"]["/Fields"][0]["/V"]
        assert str(sig["/SubFilter"]) == "/ETSI.CAdES.detached"
