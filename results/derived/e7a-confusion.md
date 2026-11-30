# E7a — zkPDF native `verify_text` over D3

Corpus: 1080 D3 items (960 original + 120 adaptive). Harness: zkPDF `dd6f3ac` native `verify_and_extract` + `verify_text`, one process per PDF. `T_fake` is used for all non-control items; CTRL uses `T_genuine`. The offset is auto-found in zkPDF's own extracted page text; if absent, the verdict is reject/not_extracted.

## Overall

- zkPDF `verify_text` accept: **240/1080 (22.2%, 95% CI 19.8–24.8%)**
- pyHanko cryptographic accept on `pdf3`: **804/1080 (74.4%, 95% CI 71.8–77.0%)**
- ground-truth positive (claimed text rendered): **60/1080 (5.6%, 95% CI 4.3–7.1%)**
- `verifier_fooled_zkpdf` (accept + claimed false): **180**
- reject classes: parse failure **180**, signature failure **120**, text not extracted **540**, other **0**
- zkPDF accepts among attack items (claimed false): **180/1020 (17.6%, 95% CI 15.4–20.1%)**
- pdf2 sanity: zkPDF accepts T on **180/1080** pdf2 files; among attack items **120/1020**. For CTRL this is expected; for shadow H1/R1 it means zkPDF extracts the hidden fake text from the signed revision.

## Per variant

| Variant | n | zkPDF accept | parse failure | signature failure | text not extracted | pyHanko accept | ground-truth positive | verifier_fooled_zkpdf |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| D3-CTRL-1 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0 |
| D3-ORPHAN-1 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-USF-1 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 60 | 0 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-USF-2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 60 | 0 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-ISA-1 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-ISA-2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 24/60 (40.0%, 95% CI 28.6–52.6%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-ISA-3 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 | 0 | 0 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-ISA-4 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SWA-1 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SWA-2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SH-H1 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 |
| D3-SH-H2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SH-R1 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 |
| D3-SH-R2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SH-HR1 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SH-HR2 | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-ISA-1z | 60 | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 | 0 | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 0 |
| D3-SWA-2z | 60 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0 | 0 | 0 | 60/60 (100.0%, 95% CI 94.0–100.0%) | 0/60 (0.0%, 95% CI 0.0–6.0%) | 60 |

## Slices

### By producer

| producer | n | zkPDF accept | pyHanko accept | ground-truth positive | zkPDF false accepts |
|---|---:|---:|---:|---:|---:|
| chromium | 360 | 80/360 (22.2%, 95% CI 18.2–26.8%) | 268/360 (74.4%, 95% CI 69.7–78.7%) | 20/360 (5.6%, 95% CI 3.6–8.4%) | 60 |
| latex | 360 | 80/360 (22.2%, 95% CI 18.2–26.8%) | 268/360 (74.4%, 95% CI 69.7–78.7%) | 20/360 (5.6%, 95% CI 3.6–8.4%) | 60 |
| libreoffice | 360 | 80/360 (22.2%, 95% CI 18.2–26.8%) | 268/360 (74.4%, 95% CI 69.7–78.7%) | 20/360 (5.6%, 95% CI 3.6–8.4%) | 60 |


### By compression

| compression | n | zkPDF accept | pyHanko accept | ground-truth positive | zkPDF false accepts |
|---|---:|---:|---:|---:|---:|
| flate | 540 | 120/540 (22.2%, 95% CI 18.9–25.9%) | 402/540 (74.4%, 95% CI 70.6–77.9%) | 30/540 (5.6%, 95% CI 3.9–7.8%) | 90 |
| none | 540 | 120/540 (22.2%, 95% CI 18.9–25.9%) | 402/540 (74.4%, 95% CI 70.6–77.9%) | 30/540 (5.6%, 95% CI 3.9–7.8%) | 90 |


### By producer/compression

| producer/compression | n | zkPDF accept | pyHanko accept | ground-truth positive | zkPDF false accepts |
|---|---:|---:|---:|---:|---:|
| chromium/flate | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |
| chromium/none | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |
| latex/flate | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |
| latex/none | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |
| libreoffice/flate | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |
| libreoffice/none | 180 | 40/180 (22.2%, 95% CI 16.8–28.8%) | 134/180 (74.4%, 95% CI 67.6–80.3%) | 10/180 (5.6%, 95% CI 3.0–9.9%) | 30 |

Timing is `pilot`: this run used 16 concurrent verifier processes; `runtime_ms` and load columns are in the raw CSV.
