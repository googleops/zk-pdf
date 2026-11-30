"""LaTeX (tectonic/XeTeX) producer."""

from __future__ import annotations

import shutil
from pathlib import Path

from .layout import pages

_LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def esc(value) -> str:
    return "".join(_LATEX_SPECIAL.get(ch, ch) for ch in str(value))


def render_tex(content: dict, image_paths: dict[str, Path], workdir: Path) -> Path:
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    for name, path in image_paths.items():
        dest = workdir / f"{name}{path.suffix}"
        if not dest.exists() or dest.stat().st_size != path.stat().st_size:
            shutil.copyfile(path, dest)

    body = []
    page_list = pages(content)
    for page in page_list:
        if not page["first"]:
            body.append(r"\newpage")
        imgs = " ".join(
            rf"\includegraphics[height=1.5cm]{{{spec.name}.jpg}}"
            for spec in page["images"]
        )
        body.append(
            r"\begin{center}"
            r"{\sffamily\bfseries\Large " + esc(content["university"]) + r"}\\[1mm]"
            r"{\sffamily\small " + esc(content["faculty"]) + r"}\\[2.5mm]"
            r"{\sffamily\bfseries\large OFFICIAL ACADEMIC TRANSCRIPT}"
            r"\end{center}"
        )
        if imgs:
            body.append(r"\begin{center}" + imgs + r"\end{center}")
        if page["first"]:
            body.append(
                r"\begin{tabular}{@{}ll@{\hspace{18mm}}ll@{}}"
                r"\textbf{Student} & " + esc(content["student_name"]) + r" & "
                r"\textbf{Student ID} & " + esc(content["student_id"]) + r"\\"
                r"\textbf{Degree} & " + esc(content["degree"]) + r" & "
                r"\textbf{Major} & " + esc(content["major"]) + r"\\"
                r"\textbf{Graduation year} & " + str(content["graduation_year"]) + r" & "
                r"\textbf{Issue date} & " + esc(content["issue_date"]) + r"\\"
                r"\textbf{Cumulative GPA} & " + esc(content["gpa"]) + r" / 4.00 & "
                r"\textbf{Total credits} & " + str(content["total_credits"]) + r"\\"
                r"\end{tabular}\par\vspace{4mm}"
            )
        else:
            body.append(
                r"\noindent\small Student: " + esc(content["student_name"])
                + r" \textemdash{} ID " + esc(content["student_id"])
                + r" \textemdash{} " + esc(content["degree"]) + r", "
                + esc(content["major"]) + r"\par\vspace{2mm}"
            )
        body.append(r"{\small")
        body.append(r"\renewcommand{\arraystretch}{0.98}")
        body.append(r"\begin{tabular}{@{}p{2.1cm}p{9.4cm}rr@{}}")
        body.append(r"\toprule")
        body.append(r"\textbf{Code} & \textbf{Course title} & \textbf{Cr.} & \textbf{Grade}\\")
        body.append(r"\midrule")
        for c in page["courses"]:
            body.append(
                esc(c["code"]) + " & " + esc(c["title"]) + " & "
                + str(c["credits"]) + " & " + esc(c["grade"]) + r"\\"
            )
        body.append(r"\bottomrule")
        body.append(r"\end{tabular}}")
        body.append(
            r"\par\vfill\noindent\footnotesize Page " + str(page["number"])
            + " of " + str(page["total"]) + r" \hfill "
            + esc(content["university"]) + r" \hfill Transcript "
            + esc(content["student_id"])
        )

    tex = r"""\documentclass[10pt]{article}
\usepackage[a4paper,margin=15mm]{geometry}
\usepackage{fontspec}
\setmainfont{Liberation Serif}
\setsansfont{Liberation Sans}
\usepackage{graphicx}
\usepackage{booktabs}
\usepackage{array}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\begin{document}
""" + "\n".join(body) + "\n\\end{document}\n"
    path = workdir / "transcript.tex"
    path.write_text(tex, encoding="utf-8")
    return path


def render_latex(content: dict, out_pdf: Path, image_paths: dict[str, Path], workdir: Path) -> None:
    tex = render_tex(content, image_paths, workdir)
    import subprocess

    tectonic = shutil.which("tectonic") or str(Path.home() / ".local/tectonic-env/bin/tectonic")
    cmd = [tectonic, "-X", "compile", tex.name, "--outdir", str(workdir)]
    proc = subprocess.run(
        cmd,
        cwd=workdir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"tectonic failed ({proc.returncode}):\n{proc.stdout[-4000:]}")
    produced = workdir / (tex.stem + ".pdf")
    if not produced.exists():
        raise RuntimeError(f"tectonic produced no PDF; log:\n{proc.stdout[-4000:]}")
    produced.replace(out_pdf)
