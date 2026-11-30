# E7d — ISA structural dependence and D2 prevalence

Artifacts for the E7d follow-up:

* `../e7c/binding-matrix.md` — code review of the seven systems.
* `isa1zz` corpus on `data/p3b-d3-adaptive` (`be0e92b` generator, `6c8afa3`
  items): 60 xref-stream bases signed with D1, then the ISA-1z page-object
  override appended.
* `d2_preconditions.py` — read-only structural scan of the 198 D2 documents
  (no PDF is modified).
* `summarize_isa1zz.py` — classic-D1 ISA-1z vs xref-stream ISA-1zz per system.
* `../../logs/e7c-report.md` §E7d — analysis and conclusions.

## Reproduce

```bash
# ISA-1zz corpus (in the data/p3b-d3-adaptive worktree)
source ~/miniconda3/etc/profile.d/conda.sh && conda activate bzd-d1
export PYTHONPATH=$PWD/data/generators
python -m d3 generate --base-sample 60 --variants D3-ISA-1zz --workers 16 \
  --manifest data/manifests/d3-adaptive-isa1zz.csv \
  --disagreements data/manifests/d3-adaptive-isa1zz-disagreements.csv \
  --review data/manifests/d3-adaptive-isa1zz-review.csv \
  --run-dir results/raw/d3-generation-isa1zz

# Seven systems on the 60 ISA-1zz items (from this worktree)
M=/home/andrew/bzd-wt/data-p3b-d3-adaptive/data/manifests/d3-adaptive-isa1zz.csv
I=/home/andrew/bzd-wt/data-p3b-d3-adaptive/data/generated/d3/items
python3 experiments/e7c/run_binding.py --system zkpdf-upstream \
  --harness experiments/e7-poc/harness/target/release/e7-harness --mode offset \
  --manifest "$M" --items-root "$I" --out results/raw/e7d/zkpdf-upstream-isa1zz.csv
# ... repeat for zkpdf-initiative, projectzkm-zkpdf, wisk, kushmanmb (offset),
# ziren (contains), ultratokenizer (coverage; fingerprint
# cef57be1a0783e1f3fe740f49448a488d871ea4f0d6f906cbff9cae676c056bb)

python experiments/e7d/summarize_isa1zz.py
python experiments/e7d/d2_preconditions.py   # bzd-d1 env, pikepdf
```

ISA-1zz results: naive zkPDF family 60/60 accept; Ziren 0/60
(`signature_failure`); ultratokenizer 0/60 (`unsigned_revision`). D2: 0/198
documents meet the append-ISA precondition; every `/Prev` chain is classic
xref.
