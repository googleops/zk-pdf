# H3′ harness (spec: `tasks/h3-efficiency.md` v2)

SPDF vs zkPDF cycles by size bucket plus same-protocol usability. Executor only; no proving.

| script | purpose | outputs |
|---|---|---|
| `resolve.py` | Resolve the fixed corpus (D1 300, D2 171) by sha256 and join the C2 claim on pdf sha256; abort if any document or claim is missing. | `work/docs.csv` |
| `native.py` | R-native (`spdf verify --json --lint strict --hash-policy legacy-sha1`) and R-native-diag (`spdf text`, `spdf text --annotations`) on `claim_mismatch`. | `results/raw/h3/native.csv`, `native-diag.csv` |
| `pilot.py` | Phase-1 pilot: 2 R-native-accepted documents per corpus × `size_bin5` bin, smallest sha256; runs R-exec-off, R-exec-strict and R-exec-prof. | `results/raw/h3/exec-{off,strict,prof}.csv`, `results/raw/h3/logs/` |
| `elf_check.py` | §4 check: pre-instrumentation ELF vs plain ELF on the pilot documents (committed output + cycles). | `work/elf-equality.csv` |
| `derive.py` | Join SPDF and reused zkPDF cycles; statistics, usability and region tables. | `results/derived/h3-*` |

## Commands

```sh
. experiments/c3-spdf/env.sh          # rust 1.87 + SP1 v5 in user space
python3 experiments/h3/resolve.py
python3 experiments/h3/native.py      # H3_WORKERS=8
python3 experiments/h3/pilot.py       # H3_WORKERS=8; --all selects all 426 accepted docs (Phase 2)
python3 experiments/h3/elf_check.py
python3 experiments/h3/derive.py
```

## Integrity / reproducibility

- Every row carries AGENTS.md rule-2 metadata plus `concurrent_load` (start/end), `elf_sha256`,
  `timing_class = pilot`. Cycle counts are load-independent; wall times are pilot only.
- Resumable: `native.py` skips rows for the same document and verifier sha256; `pilot.py` skips
  rows for the same `(run, doc_id, elf_sha256)`. Rows are appended and fsynced as they complete.
- Executor scheduler: at most 8 concurrent jobs; each launch requires
  `MemAvailable ≥ 16 GiB + est + reserved`, where `est = 1.5 ×` the largest peak RSS so far in the
  same `size_bin5` class (8 GiB before any data). Timeout 30 min per run.
- The plain ELF and the profile ELF hashes, the C2/zkPDF pins and the data pins are in
  `spdf/PINS.md`; the pilot's per-run stdout/stderr and GNU time output are under
  `results/raw/h3/logs/`.

## Pilot definition

`size_bin5` = [<32, 32–128, 128–512, 512–2048, ≥2048] KiB over `file_bytes`, boundaries
`[lo, hi)`. Per corpus and bin: the 2 R-native-accepted documents with the smallest sha256
(where available). `size_bin3` = [<10, 10–250, ≥250] KB (KB = 1000).
