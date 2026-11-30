"""Font-mode post-processing: std14, subset, full embedding.

All three producers are made to use Liberation TrueType faces.  The three
factor levels are then represented structurally:

* ``subset``  - the producer's native embedded subset (verified).
* ``full``    - the embedded subset is replaced by the full system TTF, with
                CIDToGIDMap and /W rebuilt for CID fonts.
* ``std14``   - text is re-encoded to WinAnsi and every font resource is
                replaced by a non-embedded base-14 Type 1 font.  Ghostscript
                then drops the now-unused embedded font objects.
"""

from __future__ import annotations

import io
import re
import subprocess
from pathlib import Path

import pikepdf
from fontTools.ttLib import TTFont
from pikepdf import Array, ContentStreamInstruction, Dictionary, Name, String

FONT_DIRS = {
    "LiberationSerif": {
        "Regular": "LiberationSerif-Regular.ttf",
        "Bold": "LiberationSerif-Bold.ttf",
        "Italic": "LiberationSerif-Italic.ttf",
        "BoldItalic": "LiberationSerif-BoldItalic.ttf",
    },
    "LiberationSans": {
        "Regular": "LiberationSans-Regular.ttf",
        "Bold": "LiberationSans-Bold.ttf",
        "Italic": "LiberationSans-Italic.ttf",
        "BoldItalic": "LiberationSans-BoldItalic.ttf",
    },
    "LiberationMono": {
        "Regular": "LiberationMono-Regular.ttf",
        "Bold": "LiberationMono-Bold.ttf",
        "Italic": "LiberationMono-Italic.ttf",
        "BoldItalic": "LiberationMono-BoldItalic.ttf",
    },
}
FONT_ROOT = Path("/usr/share/fonts/truetype/liberation")
BASE14 = {
    "Times-Roman",
    "Times-Bold",
    "Times-Italic",
    "Times-BoldItalic",
    "Helvetica",
    "Helvetica-Bold",
    "Helvetica-Oblique",
    "Helvetica-BoldOblique",
    "Courier",
    "Courier-Bold",
    "Courier-Oblique",
    "Courier-BoldOblique",
}


def _split_name(base_font) -> tuple[str, str]:
    text = str(base_font).lstrip("/")
    if "+" in text:
        text = text.split("+", 1)[1]
    family, _, style = text.partition("-")
    return family, style or "Regular"


def _full_font_path(base_font) -> Path:
    family, style = _split_name(base_font)
    if family not in FONT_DIRS:
        raise ValueError(f"no full-font mapping for {base_font!r}")
    if style not in FONT_DIRS[family]:
        raise ValueError(f"no full-font mapping for style {style!r} of {base_font!r}")
    return FONT_ROOT / FONT_DIRS[family][style]


def _is_subset(base_font) -> bool:
    text = str(base_font).lstrip("/")
    match = re.match(r"^[A-Z]{6}\+", text)
    return bool(match)


def _font_objects(pdf: pikepdf.Pdf):
    for obj in pdf.objects:
        if not hasattr(obj, "get"):
            continue
        if str(obj.get("/Type") or "") != "/Font":
            continue
        subtype = str(obj.get("/Subtype") or "")
        if subtype in ("/CIDFontType0", "/CIDFontType2"):
            # Descendant fonts are inspected through their Type0 parent.
            continue
        yield obj


def font_mode(pdf: pikepdf.Pdf) -> str:
    """Classify the embedded-font state of a whole PDF."""
    embedded = 0
    subset = 0
    base14 = 0
    for font in _font_objects(pdf):
        base_font = font.get("/BaseFont")
        name = str(base_font).lstrip("/")
        desc = font.get("/FontDescriptor")
        files = []
        if desc is not None:
            files = [k for k in desc.keys() if k.startswith("/FontFile")]
        # CID fonts keep the descriptor on the descendant font.
        children = font.get("/DescendantFonts")
        if children:
            child_desc = children[0].get("/FontDescriptor")
            if child_desc is not None:
                files += [k for k in child_desc.keys() if k.startswith("/FontFile")]
        if files:
            embedded += 1
            if _is_subset(base_font):
                subset += 1
        elif name in BASE14:
            base14 += 1
    if base14 and not embedded:
        return "std14"
    if embedded and subset == embedded and subset:
        return "subset"
    if embedded and subset == 0:
        return "full"
    return "mixed"


def assert_font_mode(pdf_path: Path, expected: str) -> dict:
    with pikepdf.open(pdf_path) as pdf:
        actual = font_mode(pdf)
    if actual != expected:
        raise AssertionError(f"font mode {actual!r} != expected {expected!r}")
    return {"font_mode": actual}


def _run_gs(src: Path, dst: Path, *, embed_all: bool, subset: bool) -> None:
    cmd = [
        "gs",
        "-q",
        "-dBATCH",
        "-dNOPAUSE",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        f"-dEmbedAllFonts={'true' if embed_all else 'false'}",
        f"-dSubsetFonts={'true' if subset else 'false'}",
        "-dAutoRotatePages=/None",
        "-o",
        str(dst),
        str(src),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ghostscript failed ({proc.returncode}):\n{proc.stdout[-3000:]}")


def _parse_tounicode(data: bytes) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            mapping[int(src, 16)] = bytes.fromhex(dst.decode()).decode("utf-16-be")
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for lo, hi, dst in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            start, end, base = int(lo, 16), int(hi, 16), int(dst, 16)
            for offset in range(end - start + 1):
                mapping[start + offset] = chr(base + offset)
    return mapping


def _glyph_unicode_map(subset: TTFont) -> dict[int, str]:
    """old glyph id -> unicode, for the common single-codepoint case.

    CID-keyed TrueType subsets produced by xdvipdfmx may have no ``cmap``
    table at all; in that case the caller must rely on /ToUnicode.
    """
    try:
        cmap = subset.getBestCmap()
    except KeyError:
        return {}
    out: dict[int, str] = {}
    order = subset.getGlyphOrder()
    for codepoint, glyph_name in cmap.items():
        try:
            gid = order.index(glyph_name)
        except ValueError:
            continue
        out.setdefault(gid, chr(codepoint))
    return out


def _expand_cid_font(pdf: pikepdf.Pdf, font) -> None:
    descendant = font["/DescendantFonts"][0]
    descriptor = descendant["/FontDescriptor"]
    full_path = _full_font_path(font["/BaseFont"])
    full = TTFont(full_path)
    upem = full["head"].unitsPerEm
    cmap = full.getBestCmap()
    glyph_order = full.getGlyphOrder()
    metrics = full["hmtx"].metrics

    subset = TTFont(io.BytesIO(descriptor["/FontFile2"].read_bytes()))
    reverse = _glyph_unicode_map(subset)
    tounicode = _parse_tounicode(font["/ToUnicode"].read_bytes()) if "/ToUnicode" in font else {}

    identity = str(descendant.get("/CIDToGIDMap", "/Identity")) == "/Identity"
    old_map = None
    if not identity:
        raw = descendant["/CIDToGIDMap"].read_bytes()
        old_map = [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]

    cids = set(tounicode) | set(reverse)
    if old_map is not None:
        cids |= set(range(len(old_map)))
    max_cid = max(cids) if cids else 0
    cid_to_gid = bytearray((max_cid + 1) * 2)
    width_pairs: list[tuple[int, int]] = []
    for cid in sorted(cids):
        old_gid = cid if identity else (old_map[cid] if old_map and cid < len(old_map) else 0)
        char = tounicode.get(cid) or reverse.get(old_gid)
        if not char:
            continue
        glyph = cmap.get(ord(char))
        if glyph is None:
            continue
        new_gid = glyph_order.index(glyph)
        cid_to_gid[2 * cid:2 * cid + 2] = new_gid.to_bytes(2, "big")
        advance = metrics[glyph][0]
        width_pairs.append((cid, round(advance * 1000 / upem)))

    descendant["/CIDToGIDMap"] = pdf.make_stream(bytes(cid_to_gid))
    width_array = Array()
    for cid, width in width_pairs:
        width_array.append(cid)
        width_array.append(Array([width]))
    descendant["/W"] = width_array
    descendant["/DW"] = 1000

    descriptor["/FontFile2"] = pdf.make_stream(full_path.read_bytes())
    head = full["head"]
    descriptor["/FontBBox"] = Array([head.xMin, head.yMin, head.xMax, head.yMax])
    descriptor["/Ascent"] = full["hhea"].ascent
    descriptor["/Descent"] = full["hhea"].descent

    family, style = _split_name(font["/BaseFont"])
    clean = "/" + family + ("" if style == "Regular" else "-" + style)
    font["/BaseFont"] = Name(clean)
    descendant["/BaseFont"] = Name(clean)


def _expand_simple_font(pdf: pikepdf.Pdf, font) -> None:
    descriptor = font.get("/FontDescriptor")
    if descriptor is None or "/FontFile2" not in descriptor:
        raise ValueError(f"unsupported simple font for full embedding: {font.get('/BaseFont')}")
    full_path = _full_font_path(font["/BaseFont"])
    descriptor["/FontFile2"] = pdf.make_stream(full_path.read_bytes())
    family, style = _split_name(font["/BaseFont"])
    clean = "/" + family + ("" if style == "Regular" else "-" + style)
    font["/BaseFont"] = Name(clean)


def to_full(src: Path, dst: Path) -> None:
    with pikepdf.open(src) as pdf:
        subtypes = {str(f.get("/Subtype") or "") for f in _font_objects(pdf)}
    if subtypes and "/Type0" not in subtypes:
        # Simple TrueType fonts written by LibreOffice use glyph-code strings
        # with a built-in encoding; replacing FontFile2 alone remaps them to
        # boxes.  Ghostscript can re-embed the full system font while keeping
        # the glyph mapping intact.
        _run_gs(src, dst, embed_all=True, subset=False)
    else:
        with pikepdf.open(src) as pdf:
            for font in list(_font_objects(pdf)):
                subtype = str(font.get("/Subtype") or "")
                if subtype == "/Type0":
                    _expand_cid_font(pdf, font)
                elif subtype in ("/TrueType", "/Type1"):
                    _expand_simple_font(pdf, font)
                else:
                    raise ValueError(f"unsupported font subtype {subtype} for full embedding")
            pdf.save(
                dst,
                compress_streams=True,
                object_stream_mode=pikepdf.ObjectStreamMode.disable,
                deterministic_id=True,
            )
    if font_mode(pikepdf.open(dst)) != "full":
        raise AssertionError("full-font expansion did not produce full embedding")


def _base14_name(base_font) -> str:
    family, style = _split_name(base_font)
    low = family.lower()
    if "mono" in low or "courier" in low:
        base = "Courier"
    elif "sans" in low or "arial" in low or "helvetica" in low:
        base = "Helvetica"
    else:
        base = "Times"
    bold = "bold" in style.lower()
    italic = "italic" in style.lower() or "oblique" in style.lower()
    if base == "Times":
        suffix = "-BoldItalic" if bold and italic else "-Bold" if bold else "-Italic" if italic else "-Roman"
        return base + suffix
    suffix = "-BoldOblique" if bold and italic else "-Bold" if bold else "-Oblique" if italic else ""
    return base + suffix


def to_std14(src: Path, dst: Path, scratch: Path) -> None:
    with pikepdf.open(src) as pdf:
        created: dict[str, object] = {}
        # LibreOffice shares one /Resources object across pages.  Build each
        # page's font map from the original fonts before any page is rewritten,
        # and give every page its own resource dictionary; otherwise page 2
        # sees page 1's already-replaced base-14 fonts and loses /ToUnicode.
        page_data = []
        for page in pdf.pages:
            resources = page.get("/Resources")
            fonts = resources.get("/Font") if resources is not None else None
            if resources is None or fonts is None:
                page_data.append((page, None, {}, None))
                continue
            font_map: dict[str, tuple[dict[int, str], bool]] = {}
            for name, font in fonts.items():
                mapping = (
                    _parse_tounicode(font["/ToUnicode"].read_bytes())
                    if "/ToUnicode" in font
                    else {}
                )
                is_cid = str(font.get("/Subtype") or "") == "/Type0"
                font_map[str(name)] = (mapping, is_cid)
            page_data.append((page, resources, font_map, fonts))

        for page, resources, font_map, fonts in page_data:
            if resources is None:
                continue
            new_resources = pdf.make_indirect(Dictionary(resources))
            page["/Resources"] = new_resources
            new_fonts = Dictionary()
            for name, font in fonts.items():
                base14 = _base14_name(font.get("/BaseFont"))
                if base14 not in created:
                    created[base14] = pdf.make_indirect(
                        Dictionary(
                            Type=Name.Font,
                            Subtype=Name.Type1,
                            BaseFont=Name("/" + base14),
                            Encoding=Name.WinAnsiEncoding,
                        )
                    )
                new_fonts[name] = created[base14]
            new_resources["/Font"] = new_fonts

            instructions = []
            current_font = None

            def convert(value):
                raw = bytes(value)
                mapping, is_cid = font_map.get(current_font, ({}, False))
                if mapping:
                    if is_cid:
                        chars = [
                            mapping.get(int.from_bytes(raw[i:i + 2], "big"), "\ufffd")
                            for i in range(0, len(raw) - (len(raw) % 2), 2)
                        ]
                    else:
                        chars = [mapping.get(byte, "\ufffd") for byte in raw]
                    text = "".join(chars)
                else:
                    text = raw.decode("cp1252", "replace")
                return String(text.encode("cp1252", "replace"))

            for inst in pikepdf.parse_content_stream(page):
                op = str(inst.operator)
                operands = list(inst.operands)
                if op == "Tf":
                    current_font = str(operands[0])
                elif op == "Tj" or op == "'":
                    operands[0] = convert(operands[0])
                elif op == "TJ":
                    operands[0] = Array(
                        [convert(x) if isinstance(x, String) else x for x in operands[0]]
                    )
                elif op == '"':
                    operands[2] = convert(operands[2])
                instructions.append(ContentStreamInstruction(operands, inst.operator))
            page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(instructions))

        raw = scratch / "std14-pre.pdf"
        pdf.save(
            raw,
            compress_streams=False,
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
        )
    _run_gs(raw, dst, embed_all=False, subset=True)
    if font_mode(pikepdf.open(dst)) != "std14":
        raise AssertionError("std14 conversion did not produce non-embedded base-14 fonts")


def check_native_subset(pdf_path: Path) -> None:
    mode = font_mode(pikepdf.open(pdf_path))
    if mode != "subset":
        raise AssertionError(f"producer emitted font mode {mode!r}, expected 'subset'")
