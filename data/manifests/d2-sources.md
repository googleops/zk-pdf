# D2 sources — how the public corpus was found

Collected 2026-11-28. 209 documents from 3 countries, all publicly downloadable
without login. Only metadata is committed; the PDFs live in
`data/d2-public/files/` (gitignored). No attacks were run on any D2 file.

## Policy actually applied

- Generic user agent `bzd-research-bot/1.0`; no personal information.
- ≥ 2 s between requests per host; 25 MiB cap per file.
- `robots.txt` is fetched once per host and checked per URL.
- Signature metadata is parsed structurally; no cryptographic validation was
  attempted (many issuer roots are not in the local trust store).

## Spain — BOE (200 documents)

- Discovery: web search for `site:boe.es boe dias 2026 pdf`, then the daily
  summary pages `https://www.boe.es/boe/dias/2026/11/27/` and
  `https://www.boe.es/boe/dias/2026/11/26/`.
- PDF URLs: `/boe/dias/<date>/pdfs/BOE-A-2026-*.pdf`, extracted from the
  summary HTML.
- robots: `https://www.boe.es/robots.txt` disallows `/datos/pdfs/` and partial
  sumarios, but not `/boe/dias/.../pdfs/`; the collector stays on the latter.
- Result: 200/200 downloaded files carried `/ByteRange` and a signature.
- Producer: all `Antenna House PDF Output Library 6.6.1477 (Linux64); modified
  using OpenPDF 1.3.39`; SubFilter `adbe.pkcs7.sha1`, SHA-1, RSA-2048,
  PDF 1.4.

## Chile — Diario Oficial (0 documents; blocked by robots)

- Discovery: web search for `site:diariooficial.interior.gob.cl filetype:pdf
  2026`; the daily index is
  `https://www.diariooficial.interior.gob.cl/edicionelectronica/index.php?date=DD-MM-YYYY`
  (redirects to the edition, e.g. `...&edition=44610`).
- The index lists 24–42 normas generales PDFs per day under
  `/publicaciones/YYYY/MM/DD/<edition>/01/<cve>.pdf`.
- robots: `https://www.diariooficial.interior.gob.cl/robots.txt` has
  `Disallow: /publicaciones/` and `Allow: /publicaciones/*/*/*/*/01/`.
  That allow pattern has four `*` segments, while real paths have **five**
  components before `/01/` (`2026/11/27/44610/01/...`). A robots-compliant
  matcher therefore denies every PDF; the collector downloaded none.
- This is recorded as a source limitation, not as a failure of the corpus.

## Argentina — Boletín Oficial (5 documents)

- Discovery: web search for public section PDFs on
  `https://otslist.boletinoficial.gob.ar/ots/download/<sha>/0/`.
- The daily listing `https://www.boletinoficial.gob.ar/seccion/primera/YYYYMMDD`
  exposes per-aviso POST endpoints, but the individual aviso PDFs are not
  signed; the signed artefact is the **whole-section** PDF. The section POST
  endpoint only serves the current edition, so five section PDFs from public
  search results were used (URLs in the manifest).
- robots: `https://www.boletinoficial.gob.ar/robots.txt` only disallows
  `/seccion/segunda/*`; `otslist` has no robots.txt (404, treated as
  unrestricted).
- Result: 5/5 signed; producer `Adobe PDF Library 17.0`, SubFilter
  `adbe.pkcs7.detached`, SHA-256, RSA-2048, PDF 1.5.

## Peru — El Peruano (5 attempted, 4 accepted)

- Discovery: web search for `site:elperuano.pe download pdf ...`; URLs are
  opaque `https://busquedas.elperuano.pe/api/archivo/file/<id>/*/<name>.pdf`.
- robots: `https://busquedas.elperuano.pe/robots.txt` is `Allow: /`.
- Result: 4 signed (SubFilter `ETSI.CAdES.detached`, SHA-512, RSA-2048,
  PDF 1.7, producer `GPL Ghostscript 9.23`). One file (`NL20260916.pdf`) was
  rejected for exceeding the 25 MiB cap (recorded in
  `results/raw/d2-collection/rejected.jsonl`).

## Corpus-level notes

- 209 rows, all with exactly one signature and an RSA-2048 key.
- SubFilters: `adbe.pkcs7.sha1` 200, `adbe.pkcs7.detached` 5,
  `ETSI.CAdES.detached` 4. Hashes: SHA-1 200, SHA-256 5, SHA-512 4.
- 4 Peru documents have `byterange_covers_file = false` (bytes after the last
  signed range); 5 Argentina documents have
  `first_content_stream_offset = -1` because the page content stream lives in
  an object stream.
- Chosen mix is weighted to Spain because it was the only high-volume source
  whose robots policy allowed bulk access. The comparison table in
  `results/derived/d2-vs-d1.md` therefore also reports per-country and
  per-subfilter counts so the imbalance is visible.

## P4b diversification sources

The initial corpus was 200/209 BOE. P4b keeps a deterministic 40-document BOE
sample (full 200-row list in `d2-boe-full.csv`) and adds the sources below,
each capped at 40 documents. All are public, no-login documents; robots were
checked per host; downloads are 2 s apart.

| Source | Discovery / endpoint | Robots | Signature |
|---|---|---|---|
| eGazette India | web search for `egazette.gov.in/WriteReadData/2026/`; sequential numeric PDF IDs (`277795+`) | `robots.txt` 404 → unrestricted | signed, `adbe.pkcs7.sha1`; TLS chain on the host is incomplete, so this host alone is fetched with certificate verification disabled (recorded) |
| DIO-ES (Brazil) | `ioes.dio.es.gov.br/portal/edicoes/download/<id>`, IDs descending from 11522 | no rules (404 page) | signed, ICP-Brasil |
| Porto Vitória (BR) | `diario.portovitoria.pr.gov.br/diario-oficial/versao-pdf/<id>`, IDs descending from 24445 | `Allow: /` | signed |
| Ibiporã (BR) | `diario.ibipora.pr.gov.br/diario-oficial/versao-pdf/<id>`, descending from 24424 | `Allow: /` | signed |
| Nova Friburgo (BR) | `diario.novafriburgo.rj.gov.br/diario-oficial/versao-pdf/<id>`, descending from 24157 | `Allow: /` | signed |
| Presidente Prudente (BR) | `diario.presidenteprudente.sp.gov.br/diario-oficial/versao-pdf/<id>`, descending from 24237 | `Allow: /` | signed |
| São Luís (BR) | `diariooficial.saoluis.ma.gov.br/api/editions/<id>/pdf?inline=1`, descending from 180 | no rules (404 page) | signed |
| BBPOM Pekanbaru (ID) | `pekanbaru.pom.go.id/informasi-publik` PDF links | `Allow: /` | some are signed; only signed ones enter the manifest |

Poland (Dziennik Ustaw) was tested and is signed, but its `robots.txt` is
`Disallow: /` except Googlebot, so it was **excluded**. Chile remains excluded
for the same reason. Romania, Italy, Portugal, Turkey, South Africa and Mexico
were tested and their sampled PDFs were unsigned or blocked.

## Final compliant corpus (P4b fix)

The P4b review found three compliance problems in the first diversification
attempt: a fill path that skipped the robots check, insecure TLS for two hosts,
and unconstrained ID enumeration. The final rebuild fixes all three:

- **198 rows, 10 publishers, 5 countries** (AR, BR, ES, ID, PE). This is a
  shortfall against the requested 300 rows / 6 countries; 10 publishers is met.
- **166 existing files kept** after re-checking every URL against robots.txt;
  **51 dropped** because their source needs an unverifiable TLS chain
  (40 eGazette India + 11 Porto Vitória). No downloaded file was found to be
  robots-disallowed; Chile and Poland were never downloaded.
- Fill added 32 compliant documents from DIO-ES, Ibiporã, Nova Friburgo,
  Presidente Prudente, São Luís, Pekanbaru and Bakamla, with a
  `2 * quota` request cap per source.
- `tls_verified = True` on every row; no insecure TLS is used.
- BOE is downsampled to 40 (full 200 rows in `d2-boe-full.csv`).
- Post-signature content: 73/198 documents (36.9%) have bytes after the first
  signed range — 69 DSS/VRI (LTV) and 4 metadata updates. A strict
  "no unsigned bytes after the signature" rule would falsely reject all 73.

Why the shortfall: eGazette India and Porto Vitória require an incomplete TLS
chain to be waived; the brief forbids insecure TLS. Poland (`Disallow: /`) and
Chile (`/publicaciones/` not covered by its allow pattern) remain
robots-disallowed. The remaining municipal hosts returned many 404s within the
2x request budget, so their quotas were not filled.
