"""HTML generation and the Chromium (Playwright) producer."""

from __future__ import annotations

import base64
import html
from pathlib import Path

from .layout import pages

_CSS = """
@page { size: A4; margin: 15mm; }
html, body { margin: 0; padding: 0; }
body { font-family: "Liberation Serif", serif; font-size: 10pt; color: #111; }
.page { page-break-after: always; }
.page:last-child { page-break-after: auto; }
.head { display: flex; justify-content: space-between; align-items: flex-start;
        border-bottom: 1.2pt solid #1a356e; padding-bottom: 3mm; margin-bottom: 4mm; }
.uni { font-family: "Liberation Sans", sans-serif; font-size: 16pt; font-weight: bold;
       color: #1a356e; }
.fac { font-family: "Liberation Sans", sans-serif; font-size: 10pt; }
.title { font-family: "Liberation Sans", sans-serif; font-size: 13pt; font-weight: bold;
         text-align: center; margin: 3mm 0 3mm 0; letter-spacing: 0.4pt; }
.meta { width: 100%; border-collapse: collapse; margin-bottom: 4mm; font-size: 9.5pt; }
.meta td { padding: 1mm 2mm; vertical-align: top; }
.meta .k { font-family: "Liberation Sans", sans-serif; font-weight: bold; width: 22%; }
.meta .v { width: 28%; }
table.courses { width: 100%; border-collapse: collapse; font-size: 9pt; }
table.courses th { font-family: "Liberation Sans", sans-serif; font-size: 9pt;
                   border-top: 1pt solid #222; border-bottom: 0.7pt solid #222;
                   padding: 1.4mm 1.5mm; text-align: left; background: #eef1f7; }
table.courses td { padding: 1.15mm 1.5mm; border-bottom: 0.35pt solid #bbb; }
table.courses tr:nth-child(even) td { background: #fafafa; }
td.num, th.num { text-align: right; }
td.center, th.center { text-align: center; }
.images { display: flex; gap: 4mm; align-items: center; margin: 2mm 0 0 0; }
.images img { height: 16mm; width: auto; }
.foot { position: absolute; bottom: 0; width: 100%; font-size: 8pt; color: #555;
        border-top: 0.4pt solid #999; padding-top: 1mm; }
.page { position: relative; min-height: 264mm; }
.student { font-size: 9.5pt; margin-bottom: 3mm; }
"""


def _img_data_uri(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def render_html(content: dict, image_paths: dict[str, Path]) -> str:
    esc = html.escape
    parts = []
    for page in pages(content):
        imgs = "".join(
            f'<img src="{_img_data_uri(image_paths[spec.name])}" alt="{esc(spec.name)}">'
            for spec in page["images"]
        )
        head = f"""
        <div class="head">
          <div>
            <div class="uni">{esc(content['university'])}</div>
            <div class="fac">{esc(content['faculty'])}</div>
          </div>
          <div class="images">{imgs}</div>
        </div>
        <div class="title">OFFICIAL ACADEMIC TRANSCRIPT</div>
        """
        if page["first"]:
            meta = f"""
            <table class="meta">
              <tr><td class="k">Student</td><td class="v">{esc(content['student_name'])}</td>
                  <td class="k">Student ID</td><td class="v">{esc(content['student_id'])}</td></tr>
              <tr><td class="k">Degree</td><td class="v">{esc(content['degree'])}</td>
                  <td class="k">Major</td><td class="v">{esc(content['major'])}</td></tr>
              <tr><td class="k">Graduation year</td><td class="v">{content['graduation_year']}</td>
                  <td class="k">Issue date</td><td class="v">{esc(content['issue_date'])}</td></tr>
              <tr><td class="k">Cumulative GPA</td><td class="v">{esc(content['gpa'])} / 4.00</td>
                  <td class="k">Total credits</td><td class="v">{content['total_credits']}</td></tr>
            </table>
            """
        else:
            meta = (
                f'<div class="student">Student: {esc(content["student_name"])} '
                f'&mdash; ID {esc(content["student_id"])} &mdash; '
                f'{esc(content["degree"])}, {esc(content["major"])}</div>'
            )
        rows = "".join(
            f"<tr><td>{esc(c['code'])}</td><td>{esc(c['title'])}</td>"
            f"<td class='num'>{c['credits']}</td><td class='center'>{esc(c['grade'])}</td></tr>"
            for c in page["courses"]
        )
        table = f"""
        <table class="courses">
          <thead><tr><th>Course code</th><th>Course title</th>
          <th class="num">Credits</th><th class="center">Grade</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
        """
        foot = (
            f'<div class="foot">Page {page["number"]} of {page["total"]} '
            f'&middot; {esc(content["university"])} &middot; '
            f'Transcript {esc(content["student_id"])}</div>'
        )
        parts.append(f'<section class="page">{head}{meta}{table}{foot}</section>')
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Transcript</title>
<style>{_CSS}</style></head><body>{''.join(parts)}</body></html>
"""


def _chrome_binary() -> str:
    import os
    import shutil

    candidates = [
        os.environ.get("D1_CHROMIUM"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    candidates += [
        str(path)
        for path in sorted(
            Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"),
            reverse=True,
        )
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise FileNotFoundError("no Chromium binary found (set D1_CHROMIUM)")


def render_chromium(content: dict, out_pdf: Path, image_paths: dict[str, Path], workdir: Path) -> None:
    import subprocess

    workdir.mkdir(parents=True, exist_ok=True)
    html_path = workdir / "transcript.html"
    html_path.write_text(render_html(content, image_paths), encoding="utf-8")
    profile = workdir / "chrome-profile"
    cmd = [
        _chrome_binary(),
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--no-pdf-header-footer",
        "--virtual-time-budget=2000",
        f"--user-data-dir={profile}",
        f"--print-to-pdf={out_pdf.resolve()}",
        html_path.resolve().as_uri(),
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0 or not out_pdf.exists():
        raise RuntimeError(f"chromium print failed ({proc.returncode}):\n{proc.stdout[-4000:]}")
