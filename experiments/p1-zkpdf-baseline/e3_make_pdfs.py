#!/usr/bin/env python3
"""Generate the E3 pilot PDFs in a form zkPDF's extractor actually supports.

The first pilot set (reportlab output, manifest `e3-pilot-pdfs.csv`) showed two hard limits of
zkPDF dd6f3ac's extractor, both confirmed with the native drivers in `native-tools/`:

  1. A stream filter array with more than one entry is rejected ("Multiple filters not supported").
     reportlab's compressed output uses `/Filter [ /ASCII85Decode /FlateDecode ]`.
  2. Text is only collected when `Tf` appears in the same BT..ET block as the `Tj`/`TJ` operator
     (the font is reset to None at every ET); reportlab writes `BT /F1 12 Tf 14.4 TL ET` and
     separate `BT ... Tm (..) Tj T* ET` blocks, so no text is extracted at all.

This generator therefore writes the PDFs itself (standard xref table, single `/FlateDecode`
filter or no filter, `BT /F1 12 Tf x y Td (line) Tj 0 -18 Td (line) Tj ... ET`), with:
  - pages: 1, 4, 8, 16      - content streams: Flate or uncompressed
  - images: none, one per page, one large image (raw or Flate image XObjects)
  - fonts: standard Helvetica (WinAnsi), or a subset-embedded TrueType (DejaVuSans) with a
    ToUnicode CMap and a /Differences entry for the non-ASCII glyphs
  - keys: RSA-2048/3072/4096, digests SHA-256/SHA-1, signed with pyHanko (PKCS#7 detached,
    RSA PKCS#1 v1.5, self-signed certificate)

The first text on page 1 is `Pilot transcript nXX` at offset 0.

Outputs: data/generated/e3-pilot-zkpdf/*.pdf (git-ignored), keys under .../keys/ (never committed),
manifest data/manifests/e3-pilot-zkpdf-pdfs.csv.

Usage: .venv/bin/python experiments/p1-zkpdf-baseline/e3_make_pdfs.py [--verify-native]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import random
import re
import subprocess
import sys
import zlib
from pathlib import Path

from asn1crypto import cms
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fontTools import subset as ftsubset
from fontTools.ttLib import TTFont
from pyhanko.sign import signers
from pyhanko.sign.signers.pdf_signer import IncrementalPdfFileWriter

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "data" / "generated" / "e3-pilot-zkpdf"
KEYS = OUT / "keys"
MANIFEST = REPO / "data" / "manifests" / "e3-pilot-zkpdf-pdfs.csv"
TTF = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
NATIVE = HERE / "native-tools" / "target" / "release" / "zkpdf-native-tools"

NON_ASCII = {"ü": 0x80, "ö": 0x81, "é": 0x82}
DIFFERENCES = [0x80, "/udieresis", 0x81, "/odieresis", 0x82, "/eacute"]

DOCS = [
    dict(id="n01", desc="1 page x 15 lines, Flate content", pages=1, lines=15, compress=True),
    dict(id="n02", desc="1 page x 15 lines, uncompressed content", pages=1, lines=15, compress=False),
    dict(id="n03", desc="4 pages x 45 lines, Flate", pages=4, lines=45, compress=True),
    dict(id="n04", desc="16 pages x 45 lines, Flate", pages=16, lines=45, compress=True),
    dict(id="n05", desc="16 pages x 45 lines, uncompressed", pages=16, lines=45, compress=False),
    dict(id="n06", desc="1 page x 15 lines + 1 Flate image 200x150", pages=1, lines=15, compress=True,
         images=[(200, 150, True)]),
    dict(id="n07", desc="4 pages x 30 lines + 1 Flate image 150x150 per page", pages=4, lines=30,
         compress=True, images=[(150, 150, True)] * 4),
    dict(id="n08", desc="1 page x 15 lines + 1 raw image 1200x900 (~3.2 MB)", pages=1, lines=15,
         compress=True, images=[(1200, 900, False)]),
    dict(id="n09", desc="1 page x 15 lines, subset TrueType + ToUnicode CMap, Flate", pages=1, lines=15,
         compress=True, font="ttf"),
    dict(id="n10", desc="n01 layout, RSA-3072", pages=1, lines=15, compress=True, keybits=3072),
    dict(id="n11", desc="n01 layout, RSA-4096", pages=1, lines=15, compress=True, keybits=4096),
    dict(id="n12", desc="8 pages x 45 lines + 1 Flate image 300x200 per page", pages=8, lines=45,
         compress=True, images=[(300, 200, True)] * 8),
    dict(id="n13", desc="1 page, single line, uncompressed", pages=1, lines=1, compress=False),
    dict(id="n14", desc="n01 layout, SHA-1 digest", pages=1, lines=15, compress=True, digest="sha1"),
]

COURSES = ["Calculus II", "Linear Algebra", "Probability", "Algorithms", "Databases", "Operating Systems",
           "Compiler Design", "Cryptography", "Networks", "Machine Learning", "Statistics", "Physics I"]
GRADES = ["A", "A-", "B+", "B", "B-", "C+", "A+"]


def claim(doc_id: str) -> str:
    return f"Pilot transcript {doc_id}"


def body_lines(doc_id: str, n: int, ttf: bool = False) -> list[str]:
    rng = random.Random(f"e3v2-{doc_id}")
    out = [claim(doc_id), "Student: Alice Example (ID 2026-0001)"]
    while len(out) < n:
        out.append(f"{rng.choice(['Fall', 'Spring'])} 20{rng.randint(20, 25)}: {rng.choice(COURSES)} "
                   f"({rng.randint(2, 6)} credits) grade {rng.choice(GRADES)}")
    out = out[:n]
    if ttf:
        out[1] = out[1].replace("Alice Example", "Ana Müller-José")
    return out


def pdf_str(text: str, ttf: bool) -> bytes:
    """Encode text as a PDF literal-string payload (WinAnsi or the TTF code map)."""
    out = bytearray()
    for ch in text:
        if ch in NON_ASCII:
            if not ttf:
                raise ValueError(f"non-WinAnsi char in a standard-14 document: {ch!r}")
            out.append(NON_ASCII[ch])
        else:
            out += ch.encode("cp1252")
    return bytes(out).replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def toc_map(used: set[str]) -> bytes:
    entries = []
    seen = set()
    for ch in sorted(used):
        if ch in NON_ASCII:
            code = NON_ASCII[ch]
        elif 32 <= ord(ch) < 127:
            code = ord(ch)
        else:
            continue
        uni = ord(ch)
        if code in seen:
            continue
        seen.add(code)
        entries.append(f"<{code:02X}> <{uni:04X}>")
    body = "\n".join(entries)
    return (f"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
{len(entries)} beginbfchar
{body}
endbfchar
endcmap
CMapName currentdict /CMap defineresource pop
end
end
""").encode()


def ttf_subset(used: set[str]) -> bytes:
    font = TTFont(TTF)
    options = ftsubset.Options()
    options.layout_features = []
    options.name_IDs = ["*"]
    options.notdef_outline = True
    sub = ftsubset.Subsetter(options=options)
    sub.populate(unicodes=[ord(c) for c in used if c in NON_ASCII or 32 <= ord(c) < 127])
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def image_obj(w: int, h: int, compress: bool, seed: int) -> bytes:
    raw = random.Random(seed).randbytes(w * h * 3)
    filt = ""
    data = raw
    if compress:
        data = zlib.compress(raw, 6)
        filt = " /Filter /FlateDecode"
    return (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
            f"/BitsPerComponent 8 /Length {len(data)}{filt} >>\nstream\n").encode() + data + b"\nendstream"


def build_pdf(doc: dict) -> bytes:
    ttf = doc.get("font") == "ttf"
    pages = doc["pages"]
    lines = body_lines(doc["id"], doc["lines"], ttf)
    imgs = doc.get("images", [])

    plan: dict[str, int] = {}

    def alloc(name: str) -> int:
        plan[name] = len(plan) + 1
        return plan[name]

    cat = alloc("catalog")
    pages_id = alloc("pages")
    font = alloc("font")
    if ttf:
        tounicode = alloc("tounicode")
        fd = alloc("fd")
        ff = alloc("ff")
    page_ids, content_ids, image_ids = [], [], {}
    for p in range(pages):
        page_ids.append(alloc(f"page{p}"))
        content_ids.append(alloc(f"content{p}"))
        if imgs:
            k = p % len(imgs)
            if k not in image_ids:
                image_ids[k] = alloc(f"image{k}")
    objects = [b""] * len(plan)

    def put(n: int, body: bytes) -> None:
        objects[n - 1] = body

    for p in range(pages):
        ops = [b"BT /F1 12 Tf 60 782 Td"]
        for i, line in enumerate(lines):
            if i:
                ops.append(b"0 -18 Td")
            ops.append(b"(" + pdf_str(line, ttf) + b") Tj")
        ops.append(b"ET")
        if imgs:
            iw, ih, _ic = imgs[p % len(imgs)]
            ops.append(f"q {iw} 0 0 {ih} 60 60 cm /Im0 Do Q".encode())
        put(content_ids[p], stream_obj(b" ".join(ops) + b"\n", doc["compress"]))
    if imgs:
        for k, (iw, ih, ic) in enumerate(imgs):
            put(image_ids[k], image_obj(iw, ih, ic, seed=k + 1))

    if ttf:
        used = set("".join(lines))
        fontfile = ttf_subset(used)
        put(ff, (f"<< /Length {len(fontfile)} /Length1 {len(fontfile)} >>\nstream\n").encode()
                + fontfile + b"\nendstream")
        put(fd, (b"<< /Type /FontDescriptor /FontName /DejaVuSans /Flags 32 "
                 b"/FontBBox [-1021 -463 1793 1232] /ItalicAngle 0 /Ascent 928 /Descent -236 "
                 b"/CapHeight 700 /StemV 80 " + f"/FontFile2 {ff} 0 R >>".encode()))
        widths = " ".join(["500"] * (255 - 32 + 1))
        diffs = " ".join(str(x) for x in DIFFERENCES)
        put(font, (f"<< /Type /Font /Subtype /TrueType /BaseFont /DejaVuSans /FirstChar 32 "
                   f"/LastChar 255 /Widths [{widths}] /FontDescriptor {fd} 0 R "
                   f"/Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding "
                   f"/Differences [{diffs}] >> /ToUnicode {tounicode} 0 R >>").encode())
        put(tounicode, stream_obj(toc_map(used), True))
    else:
        put(font, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    put(pages_id, f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode())
    put(cat, f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    for p, pid in enumerate(page_ids):
        res = f"/Font << /F1 {font} 0 R >>"
        if imgs:
            res += f" /XObject << /Im0 {image_ids[p % len(imgs)]} 0 R >>"
        put(pid, (f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595.28 841.89] "
                  f"/Resources << {res} >> /Contents {content_ids[p]} 0 R >>").encode())

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {cat} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def stream_obj(data: bytes, compress: bool) -> bytes:
    if compress:
        data = zlib.compress(data, 9)
        head = f"<< /Length {len(data)} /Filter /FlateDecode >>"
    else:
        head = f"<< /Length {len(data)} >>"
    return head.encode() + b"\nstream\n" + data + b"\nendstream"


def make_key(bits: int) -> tuple[Path, Path]:
    KEYS.mkdir(parents=True, exist_ok=True)
    key_pem, cert_pem = KEYS / f"signer{bits}.key", KEYS / f"signer{bits}.pem"
    if key_pem.exists() and cert_pem.exists():
        return key_pem, cert_pem
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"P1 Pilot Signer RSA-{bits}")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=False)
            .sign(key, hashes.SHA256()))
    key_pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    cert_pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return key_pem, cert_pem


def sign(src: Path, dst: Path, key_pem: Path, cert_pem: Path, md: str) -> None:
    signer = signers.SimpleSigner.load(key_file=str(key_pem), cert_file=str(cert_pem), prefer_pss=False)
    meta = signers.PdfSignatureMetadata(field_name="P1Signature", md_algorithm=md,
                                        reason="P1 E3 pilot", name="P1 pilot signer")
    with open(src, "rb") as inf, open(dst, "wb") as outf:
        signers.sign_pdf(IncrementalPdfFileWriter(inf), meta, signer=signer, output=outf)


def signature_info(data: bytes) -> tuple[str, str]:
    m = re.search(rb"/Contents\s*<([0-9A-Fa-f\s]+)>", data)
    info = cms.ContentInfo.load(bytes.fromhex(re.sub(rb"\s", b"", m.group(1)).decode()))
    si = info["content"]["signer_infos"][0]
    return (si["signature_algorithm"]["algorithm"].native, si["digest_algorithm"]["algorithm"].native)


def structure(data: bytes) -> dict:
    return {
        "revisions": data.count(b"startxref"),
        "objects": len(re.findall(rb"(?m)^\d+ \d+ obj\b", data)),
        "flate_streams": data.count(b"/FlateDecode"),
        "objstm_streams": data.count(b"/ObjStm"),
        "images": data.count(b"/Subtype /Image"),
        "sig_signature_algorithm": signature_info(data)[0],
        "sig_digest_algorithm": signature_info(data)[1],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify-native", action="store_true",
                    help="run the native extractor on each signed PDF and check the claim")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for doc in DOCS:
        raw = OUT / f"{doc['id']}-unsigned.pdf"
        signed = OUT / f"{doc['id']}.pdf"
        bits = doc.get("keybits", 2048)
        md = doc.get("digest", "sha256")
        key_pem, cert_pem = make_key(bits)
        raw.write_bytes(build_pdf(doc))
        sign(raw, signed, key_pem, cert_pem, md)
        data = signed.read_bytes()
        row = {
            "id": doc["id"], "desc": doc["desc"], "pages": doc["pages"], "lines_per_page": doc["lines"],
            "compress": int(doc["compress"]), "n_images": len(doc.get("images", [])),
            "font": doc.get("font", "helvetica"), "key_bits": bits, "digest": md,
            "substring": claim(doc["id"]), "page": 0, "offset": 0,
            "unsigned_bytes": raw.stat().st_size, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), **structure(data),
            "path": str(signed.relative_to(REPO)),
        }
        if NATIVE.exists():
            out = subprocess.run([str(NATIVE), "claim", str(signed), "0", claim(doc["id"])],
                                 capture_output=True, text=True).stdout.strip()
            row["native_claim_offset"] = out
            ver = subprocess.run([str(NATIVE), "verify", str(signed)], capture_output=True, text=True).stdout.strip()
            row["native_verify"] = ver.split(" ")[0]
        rows.append(row)
        print(f"{doc['id']}: {len(data):>9,} B  native_claim_offset={row.get('native_claim_offset', '?')}  "
              f"{row.get('native_verify', '')}  {doc['desc']}")
    with open(MANIFEST, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    bad = [r["id"] for r in rows if r.get("native_claim_offset") not in (None, "0")]
    if bad:
        print(f"WARNING: claim not at offset 0 for {bad}", file=sys.stderr)
    print(f"manifest: {MANIFEST} ({len(rows)} docs)")


if __name__ == "__main__":
    main()
