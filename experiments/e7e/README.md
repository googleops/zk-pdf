# E7e — SWA-2z prevalence and genuine-D2 usability

Artifacts for the E7e follow-up:

* `text_harness/` — dumps zkPDF's page-1 text (hex) plus signature status.
* `d2_claims.py` — picks a page-1 claim found by both Poppler and zkPDF.
* `run_usable.py` — runs the seven systems on genuine D2 claims.
* `summarize_usable.py` — accept/reject rates, weighted and end-to-end.
* `d2_variant_preconditions.py` — read-only SWA-2z/USF/ISA prevalence.
* `../../logs/e7c-report.md` §E7e — mechanics, results, interpretation.

## Reproduce

```bash
export PATH=$HOME/.cargo/bin:$HOME/miniconda3/envs/p1-build/bin:$PATH
export CC=x86_64-conda-linux-gnu-gcc CXX=x86_64-conda-linux-gnu-g++
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=x86_64-conda-linux-gnu-gcc
cargo build --release --manifest-path experiments/e7e/text_harness/Cargo.toml

python3 experiments/e7e/d2_claims.py
python3 experiments/e7e/run_usable.py
python3 experiments/e7e/summarize_usable.py
python3 experiments/e7e/d2_variant_preconditions.py   # needs bzd-d1 pikepdf? no, plain regex
```

Results: `results/derived/e7e-d2-usability.{csv,md}` and
`e7e-d2-variant-prevalence.{csv,md}`. D2 is read-only.

D2 has 198 manifest rows but 171 unique files (27 duplicate retrievals); the
file-level analysis deduplicates by `doc_id`. Page-1 claim construction yields
81/171 common tokens; the usability table reports both the claim-conditioned
rate (n=81 text systems, 171 ultratokenizer) and an end-to-end rate over 171
where an unavailable claim counts as failure.

Headline: SWA-2z structural precondition 171/171 (100%), zkPDF signature-valid
168/171 (98.2%; weighted 95.2/92.9%); ISA-1zz 0/171. ZkPDF-family claim-
conditioned usability 96–98%, end-to-end ~46%; Ziren 3/81; ultratokenizer
0/171 (narrow profile: 108 invalid CMS, 44 unsigned revision from DSS/VRI).
