# Pins for the ELTIKOM docx build

Build date: 2026-11-29. Host: AMD Ryzen Threadripper 3960X, 125 GiB RAM, Ubuntu 24.04.

## LibreOffice (headless PDF conversion)

- Version: **LibreOffice 25.8.7.3** (`soffice --version` prints
  `LibreOffice 25.8.7.3 30742500f2d3eb4366ac312fa33d3dcabdb3eba5`).
- Source: official documentfoundation.org tarball
  `https://download.documentfoundation.org/libreoffice/stable/25.8.7/deb/x86_64/LibreOffice_25.8.7_Linux_x86-64_deb.tar.gz`
- Tarball SHA-256: `7f4d7b2e36921eec5122c655249a24cc88935ee357e8261fd3bccd15aa1f7b9f`
- Install prefix (user space, no sudo): `~/opt/libreoffice-25.8.7`, extracted with
  `dpkg-deb -x` from the `.deb` files in the tarball.
- Executable: `~/opt/libreoffice-25.8.7/opt/libreoffice25.8/program/soffice`

## Python / docx builder

- Interpreter: `~/venvs/bzd-paper/bin/python`
- `python-docx` 1.2.0
- Builder: `paper/eltikom/build_docx.py`
- Template: `paper/eltikom/template-eltikom-rev-31-jan-2026.docx` (unmodified journal template)

## Build and conversion

```sh
~/venvs/bzd-paper/bin/python paper/eltikom/build_docx.py
~/opt/libreoffice-25.8.7/opt/libreoffice25.8/program/soffice \
  -env:UserInstallation=file://$HOME/opt/lo-profile \
  --headless --convert-to pdf --outdir paper/eltikom/out \
  paper/eltikom/out/manuscript-eltikom.docx
```

Outputs (git-ignored, `paper/eltikom/out/`):

- `manuscript-eltikom.docx` sha256 `ad4844576621ee665e7225f9f0b9d6fcbb2653e987d158f5550c285065edecc8`
- `manuscript-eltikom.pdf` sha256 `1a2abd9d57b9d83a8faedd0a7e86766cc8415b7a6fdca5303e6bce67d3199ea1`
- PDF: **9 pages**, A4 (595.304 x 841.89 pt).

Page PNGs for review: `paper/eltikom/out/page-1.png`, `paper/eltikom/out/page-5.png`
(110 dpi, produced with `pdftoppm` from poppler-utils).
