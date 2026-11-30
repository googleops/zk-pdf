# C2 raw evidence

The uncompressed files in this directory are git-ignored (the CSV repeats full metadata on every
row: 64 MB; the logs are 3 MB). Committed archives:

| file | bytes | sha256 | contents |
|---|---:|---|---|
| `c2-runs.csv.gz` | 950660 | `fbcb51ed6a6bc7c27e5009e75e4569c8629d01c2e5263b69b25dd806a40b1357` | gzip of `c2-runs.csv` (sha256 `419e9e6f0adbf352358640662247d2f667409f735971fad8232c8573c0ee3a4c`) |
| `c2-determinism-runs.csv.gz` | 45567 | `2607dd094f2842080b709d4fe747d3029c30740ad65a60e121902542119a9c37` | gzip of the 2-rep determinism runs |
| `logs.tar.gz` | 452264 | `37111fce58ad36ac9b216a3b97bba015f7b936cf00a381c4ba6515239b165ebb` | per-run stdout/stderr/GNU-time/load snapshots |
| `native-claims.jsonl` | 272839 | `9417b595330d9a7cf95c7a3bf447067da9aa24186177582088162eb683398693` | native claim/reject records |

`c2-runs.csv`: 35937 metric rows = 905 runs over 449 documents; 864 runs
have `valid_claim=1`. Long schema (AGENTS rule 2) plus `phase` and `concurrent_load` (rule 5).

Regenerate the archives with `python experiments/c2/archive_raw.py`; the derived tables in
`results/derived/c2-*` are produced by `experiments/c2/c2_analyze.py` from the uncompressed CSV.
