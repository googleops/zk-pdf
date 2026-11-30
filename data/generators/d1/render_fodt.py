"""LibreOffice producer: build a flat ODT (FODT) and convert it to PDF."""

from __future__ import annotations

import base64
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

from .layout import pages

_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink"'
)

_STYLES = """
<office:font-face-decls>
  <style:font-face style:name="Liberation Serif" svg:font-family="'Liberation Serif'"/>
  <style:font-face style:name="Liberation Sans" svg:font-family="'Liberation Sans'"/>
</office:font-face-decls>
<office:styles>
  <style:default-style style:family="paragraph">
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="10pt"/>
  </style:default-style>
  <style:style style:name="P" style:family="paragraph">
    <style:paragraph-properties fo:margin-bottom="0.06cm"/>
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="10pt"/>
  </style:style>
  <style:style style:name="PB" style:family="paragraph">
    <style:paragraph-properties fo:break-before="page" fo:margin-bottom="0.06cm"/>
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="10pt"/>
  </style:style>
  <style:style style:name="Title" style:family="paragraph">
    <style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.1cm"/>
    <style:text-properties style:font-name="Liberation Sans" fo:font-size="16pt"
                           fo:font-weight="bold" fo:color="#1a356e"/>
  </style:style>
  <style:style style:name="PBTitle" style:family="paragraph">
    <style:paragraph-properties fo:break-before="page" fo:text-align="center" fo:margin-bottom="0.1cm"/>
    <style:text-properties style:font-name="Liberation Sans" fo:font-size="16pt"
                           fo:font-weight="bold" fo:color="#1a356e"/>
  </style:style>
  <style:style style:name="Sub" style:family="paragraph">
    <style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.15cm"/>
    <style:text-properties style:font-name="Liberation Sans" fo:font-size="9pt"/>
  </style:style>
  <style:style style:name="H2" style:family="paragraph">
    <style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.3cm"/>
    <style:text-properties style:font-name="Liberation Sans" fo:font-size="12pt"
                           fo:font-weight="bold"/>
  </style:style>
  <style:style style:name="Small" style:family="paragraph">
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="8pt" fo:color="#555555"/>
  </style:style>
  <style:style style:name="Right" style:family="paragraph">
    <style:paragraph-properties fo:text-align="end"/>
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="9pt"/>
  </style:style>
  <style:style style:name="Center" style:family="paragraph">
    <style:paragraph-properties fo:text-align="center"/>
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="9pt"/>
  </style:style>
  <style:style style:name="CellHead" style:family="paragraph">
    <style:text-properties style:font-name="Liberation Sans" fo:font-size="9pt"
                           fo:font-weight="bold"/>
  </style:style>
  <style:style style:name="Cell" style:family="paragraph">
    <style:text-properties style:font-name="Liberation Serif" fo:font-size="9pt"/>
  </style:style>
  <style:style style:name="Bold" style:family="text">
    <style:text-properties fo:font-weight="bold"/>
  </style:style>
</office:styles>
<office:automatic-styles>
  <style:page-layout style:name="pm1">
    <style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm"
      fo:margin-top="1.5cm" fo:margin-bottom="1.5cm" fo:margin-left="1.5cm"
      fo:margin-right="1.5cm"/>
  </style:page-layout>
  <style:style style:name="Courses" style:family="table">
    <style:table-properties style:width="18cm" table:align="margins"/>
  </style:style>
  <style:style style:name="ColCode" style:family="table-column">
    <style:table-column-properties style:column-width="2.4cm"/>
  </style:style>
  <style:style style:name="ColTitle" style:family="table-column">
    <style:table-column-properties style:column-width="10.4cm"/>
  </style:style>
  <style:style style:name="ColNum" style:family="table-column">
    <style:table-column-properties style:column-width="2.2cm"/>
  </style:style>
  <style:style style:name="TCell" style:family="table-cell">
    <style:table-cell-properties fo:border="0.4pt solid #999999" fo:padding="0.05cm"/>
  </style:style>
  <style:style style:name="TCellHead" style:family="table-cell">
    <style:table-cell-properties fo:border="0.4pt solid #666666" fo:padding="0.06cm"
                                 fo:background-color="#eef1f7"/>
  </style:style>
  <style:style style:name="Meta" style:family="table">
    <style:table-properties style:width="18cm" table:align="margins"/>
  </style:style>
  <style:style style:name="MCol" style:family="table-column">
    <style:table-column-properties style:column-width="4.5cm"/>
  </style:style>
  <style:style style:name="MVal" style:family="table-column">
    <style:table-column-properties style:column-width="4.5cm"/>
  </style:style>
  <style:style style:name="MCell" style:family="table-cell">
    <style:table-cell-properties fo:padding="0.04cm"/>
  </style:style>
  <style:style style:name="MLabel" style:family="table-cell">
    <style:table-cell-properties fo:padding="0.04cm"/>
  </style:style>
</office:automatic-styles>
<office:master-styles>
  <style:master-page style:name="Standard" style:page-layout-name="pm1"/>
</office:master-styles>
"""


def _p(text: str, style: str = "P") -> str:
    return f'<text:p text:style-name="{style}">{escape(str(text))}</text:p>'


def _cell(text: str, style: str = "Cell", cell_style: str = "TCell") -> str:
    return (
        f'<table:table-cell table:style-name="{cell_style}" office:value-type="string">'
        f'<text:p text:style-name="{style}">{escape(str(text))}</text:p>'
        f"</table:table-cell>"
    )


def _image(path: Path, name: str) -> str:
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return (
        f'<draw:frame draw:name="{escape(name)}" text:anchor-type="as-char" '
        'svg:width="1.55cm" svg:height="1.55cm">'
        f"<draw:image><office:binary-data>{data}</office:binary-data></draw:image>"
        "</draw:frame>"
    )


def _meta_line(label: str, value: str) -> str:
    return (
        f'<table:table-cell table:style-name="MCell" office:value-type="string">'
        f'<text:p text:style-name="Cell"><text:span text:style-name="Bold">{escape(label)}</text:span>'
        f"</text:p></table:table-cell>"
        f'<table:table-cell table:style-name="MCell" office:value-type="string">'
        f'<text:p text:style-name="Cell">{escape(value)}</text:p></table:table-cell>'
    )


def render_fodt(content: dict, image_paths: dict[str, Path], workdir: Path) -> Path:
    body = []
    page_list = pages(content)
    for page in page_list:
        first_style = "Title" if page["first"] else "PBTitle"
        body.append(_p(content["university"], first_style))
        body.append(_p(content["faculty"], "Sub"))
        body.append(_p("OFFICIAL ACADEMIC TRANSCRIPT", "H2"))
        if page["images"]:
            frames = " ".join(_image(image_paths[s.name], s.name) for s in page["images"])
            body.append(f'<text:p text:style-name="Center">{frames}</text:p>')
        if page["first"]:
            body.append('<table:table table:name="Meta" table:style-name="Meta">')
            body.append('<table:table-column table:style-name="MCol" table:number-columns-repeated="4"/>')
            body.append(
                "<table:table-row>"
                + _meta_line("Student", content["student_name"])
                + _meta_line("Student ID", content["student_id"])
                + "</table:table-row>"
            )
            body.append(
                "<table:table-row>"
                + _meta_line("Degree", content["degree"])
                + _meta_line("Major", content["major"])
                + "</table:table-row>"
            )
            body.append(
                "<table:table-row>"
                + _meta_line("Graduation year", str(content["graduation_year"]))
                + _meta_line("Issue date", content["issue_date"])
                + "</table:table-row>"
            )
            body.append(
                "<table:table-row>"
                + _meta_line("Cumulative GPA", f"{content['gpa']} / 4.00")
                + _meta_line("Total credits", str(content["total_credits"]))
                + "</table:table-row>"
            )
            body.append("</table:table>")
        else:
            body.append(
                _p(
                    f"Student: {content['student_name']} — ID {content['student_id']} — "
                    f"{content['degree']}, {content['major']}",
                    "P",
                )
            )
        body.append(f'<table:table table:name="Courses{page["number"]}" table:style-name="Courses">')
        body.append('<table:table-column table:style-name="ColCode"/>')
        body.append('<table:table-column table:style-name="ColTitle"/>')
        body.append('<table:table-column table:style-name="ColNum"/>')
        body.append('<table:table-column table:style-name="ColNum"/>')
        body.append(
            "<table:table-row>"
            + _cell("Code", "CellHead", "TCellHead")
            + _cell("Course title", "CellHead", "TCellHead")
            + _cell("Credits", "CellHead", "TCellHead")
            + _cell("Grade", "CellHead", "TCellHead")
            + "</table:table-row>"
        )
        for c in page["courses"]:
            body.append(
                "<table:table-row>"
                + _cell(c["code"])
                + _cell(c["title"])
                + _cell(c["credits"])
                + _cell(c["grade"])
                + "</table:table-row>"
            )
        body.append("</table:table>")
        body.append(
            _p(
                f"Page {page['number']} of {page['total']} · {content['university']} · "
                f"Transcript {content['student_id']}",
                "Small",
            )
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<office:document {_NS} office:version="1.3" '
        'office:mimetype="application/vnd.oasis.opendocument.text">'
        + _STYLES
        + "<office:body><office:text>"
        + "".join(body)
        + "</office:text></office:body></office:document>\n"
    )
    workdir.mkdir(parents=True, exist_ok=True)
    path = workdir / "transcript.fodt"
    path.write_text(xml, encoding="utf-8")
    return path


def _soffice() -> str:
    candidates = (
        shutil.which("soffice"),
        str(Path.home() / "portable/lo/opt/libreoffice25.8/program/soffice"),
    )
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise FileNotFoundError("soffice not found (looked in PATH and ~/portable/lo)")


def render_libreoffice(content: dict, out_pdf: Path, image_paths: dict[str, Path], workdir: Path) -> None:
    fodt = render_fodt(content, image_paths, workdir)
    profile = workdir / "lo-profile"
    import os

    env = dict(os.environ)
    env["HOME"] = str(workdir)
    cmd = [
        _soffice(),
        f"-env:UserInstallation=file://{profile}",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf:writer_pdf_Export",
        "--outdir",
        str(workdir),
        str(fodt),
    ]
    proc = subprocess.run(
        cmd,
        cwd=workdir,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=300,
    )
    produced = workdir / "transcript.pdf"
    if proc.returncode != 0 or not produced.exists():
        raise RuntimeError(f"libreoffice failed ({proc.returncode}):\n{proc.stdout[-4000:]}")
    produced.replace(out_pdf)
