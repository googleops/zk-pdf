"""Structural statistics extracted from the final signed PDF."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pikepdf


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _stream_stats(obj):
    try:
        raw = obj.read_raw_bytes()
    except Exception:
        return None
    try:
        decoded = obj.read_bytes()
    except Exception:
        decoded = None
    return raw, decoded


def page_content_stream(pdf: pikepdf.Pdf, page_number: int = 1):
    page = pdf.pages[page_number - 1]
    contents = page.Contents
    if isinstance(contents, pikepdf.Array):
        if len(contents) == 0:
            raise RuntimeError(f"page {page_number} has no content stream")
        first = contents[0]
    else:
        first = contents
    return first


def _find_stream_offset(raw: bytes, objgen: tuple[int, int]) -> int:
    number, generation = objgen
    pattern = re.compile(rb"(?m)^%d %d obj\b" % (number, generation))
    for match in pattern.finditer(raw):
        stream_at = raw.find(b"stream", match.end())
        if stream_at < 0:
            continue
        data_start = stream_at + len(b"stream")
        if raw[data_start:data_start + 2] == b"\r\n":
            data_start += 2
        elif raw[data_start:data_start + 1] in (b"\r", b"\n"):
            data_start += 1
        return data_start
    raise RuntimeError(f"could not locate object {objgen} stream in file")


def _byte_range(raw: bytes) -> tuple[int, bytes]:
    match = re.search(rb"/ByteRange\s*\[\s*([0-9\s]+)\]", raw)
    if not match:
        raise RuntimeError("signature has no /ByteRange")
    numbers = [int(x) for x in match.group(1).split()]
    if len(numbers) != 4:
        raise RuntimeError(f"unexpected /ByteRange: {numbers}")
    signed = numbers[1] + numbers[3]
    return signed, match.group(1)


def count_revisions(raw: bytes) -> int:
    # Every incremental revision ends with startxref.  Content streams are
    # binary and our generator never writes that token into one.
    return raw.count(b"startxref")


def collect(path: Path) -> dict:
    raw = path.read_bytes()
    with pikepdf.open(path) as pdf:
        num_objects = int(pdf.trailer.Size)
        num_streams = 0
        for obj in pdf.objects:
            if _stream_stats(obj) is not None:
                num_streams += 1
        content = page_content_stream(pdf, 1)
        objgen = tuple(content.objgen)
        compressed = len(content.read_raw_bytes())
        inflated = len(content.read_bytes())
        filter_name = str(content.get("/Filter") or "")
    signed_bytes, byte_range = _byte_range(raw)
    return {
        "file_sha256": sha256_file(path),
        "file_bytes": len(raw),
        "num_objects": num_objects,
        "num_streams": num_streams,
        "num_revisions": count_revisions(raw),
        "signed_byterange_bytes": signed_bytes,
        "content_stream_offset": _find_stream_offset(raw, objgen),
        "content_stream_compressed_bytes": compressed,
        "content_stream_inflated_bytes": inflated,
        "content_stream_filter": filter_name,
    }
