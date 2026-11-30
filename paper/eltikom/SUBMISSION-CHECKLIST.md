# Jurnal ELTIKOM: submission checklist (fast route)

Draft: `poliban/manuscript-eltikom-draft.docx` (built from `paper/eltikom/manuscript.md`).
Checked on 2026-11-29 against the rules stated in the journal's template
(`poliban/template-eltikom-rev-31-jan 2026.docx`).

## Template rules: status

| Rule (from the template) | Status |
|---|---|
| Use the ELTIKOM Word template and its styles | ✅ built into the template's own styles |
| Length 8 to 12 pages | ✅ 10 pages (LibreOffice render; Word may differ by ±1) |
| Original research order: I. Introduction, II. Research Method, III. Results and Discussion, IV. Conclusion | ✅ |
| Title in uppercase, at most 15 words | ✅ 9 words, uppercase |
| Abstract 150 to 250 words, no citations; states background, problem, objective, results, conclusion | ✅ 249 words, no citations |
| 3 to 5 keywords in alphabetical order | ✅ 5 keywords, alphabetical |
| At least 25 references, IEEE format, all cited in the text | ✅ 27 references, all cited, IEEE numbering by first use |
| 80% primary references from the last ten years | ✅ 22/27 = 81% are papers from 2019 to 2026 (the other 5 are 2 standards, an RFC and 2 project documentation pages) |
| Figures ≥ 300 dpi, labels below, "Figure N" | ✅ 600 dpi, captions below |
| Tables labelled above, "Table N", 8 pt | ✅ |
| Font in figures: Times New Roman, 8 to 11 pt | ⚠️ figures use Liberation Serif, which has the same letter widths as Times New Roman (TNR isn't installed on the build host). Usually accepted; to be strict, install TNR and re-run the figure notebook |
| Use italics for emphasis, no underlining | ✅ |
| Decimal point "0.25", not "0,25" | ✅ |
| AI-use declaration | ⚠️ drafted; **authors must confirm the wording** |
| CRediT authorship statement | ⚠️ drafted; **co-author roles must be confirmed** |
| Declaration of competing interest | ✅ template default text |
| Acknowledgment (optional) | ✅ removed |
| Data availability | ✅ template default "Data will be made available on request." (change it if you publish the artifact) |
| Funding | ✅ Faculty of Engineering, Widya Mandala Surabaya Catholic University (add the grant/contract number if there is one) |

## What only you can fill (highlighted yellow in the docx)

1. ~~Author names, affiliations, e-mails~~ done (Andrew Febrian Miyata is the corresponding author `*`).
2. CRediT: drafted from the project record for Andrew; the roles of Devi Dwi Purwanto, Slamet Winardi and Albert Gunadhi are typical supervisor/reviewer roles and **must be confirmed by them**.
3. ~~Funding statement~~ done; add a grant/contract number if the faculty issued one.
4. AI-use declaration: confirm or edit the wording.
5. Reference [ISO 32000-2] is marked UNVERIFIED because iso.org blocked automated access. Open
   https://www.iso.org/standard/75839.html and fill in the edition year, or delete the reference
   (the count stays at 26 ≥ 25 and the primary share rises to 22/26 = 85%).

## Before uploading

- Open the docx in Microsoft Word once and check that the page count is still 8 to 12 and that the
  figures sit at the top or bottom of a page (the template asks for that; move them in Word if needed).
- Remove the yellow highlights after you fill in the fields.
- Received/Revised/Accepted dates, DOI and volume/page fields stay as `xx`; the editors fill them in.

## Rebuild after editing the source (optional)

```sh
cd <repo-root>   # the release checkout, or the docs-manuscript worktree
python3 paper/gen_numbers.py                     # must report 0 mismatches
~/venvs/bzd-paper/bin/python paper/eltikom/build_docx.py
```
If you edit the docx directly in Word instead, that is fine for submission. Just don't run the
builder afterwards, because it would overwrite your edits.
