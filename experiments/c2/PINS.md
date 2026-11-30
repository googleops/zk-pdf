# PINS — C2 cost model

All work is user space, no `sudo`, no shared toolchain change. The zkPDF builds and the native
claim tools are reused read-only from the P1 worktree.

## Host and toolchain

Host and full P1 toolchain record: `../p1-toolchain-zkpdf-baseline/experiments/p1-zkpdf-baseline/PINS.md`.
Summary: AMD Ryzen Threadripper 3960X (24C/48T), 125 GiB, Ubuntu 24.04.2, SP1 v5.0.0
(`cargo-prove sp1 (38f0f14)`), zkVM rustc 1.85.0-dev, host rustc 1.87.0, sp1-sdk 5.0.4,
sp1-core-executor 5.0.0. `env.sh` from that worktree supplies PATH, conda `p1-build`, Go and
`SP1_PROVER=cpu`.

Analysis environment: conda `myenv`, Python 3.12.11, numpy 2.1.3, pandas 2.3.1, scipy 1.16.1,
matplotlib 3.10.3, scikit-learn 1.7.1. No package was installed for C2.

## zkPDF

| Item | Value |
|---|---|
| repository | `https://github.com/privacy-ethereum/zkpdf` |
| commit | `dd6f3ac69ccb5be3d2ef0130bb8e33b2f52d1e18` |
| stock profiler tree | `/home/andrew/bzd-wt/exp-p1-toolchain-zkpdf-baseline/experiments/p1-zkpdf-baseline/vendor/zkpdf-e3` |
| opt profiler tree | `.../vendor/zkpdf-opt-e3` (`zkpdf-opt.patch`: sha2 0.10.9 → sp1-patches `0b1945ee`, rsa 0.9.6 → `ecd3092f`) |
| stock guest ELF sha256 | `2b028f172607c646d0b5508306fcf648f9d07fd113aaca0586b9f1aa91d0e8c7` |
| opt guest ELF sha256 | `938730bb1bb8f93cc2bba718ac49ae8bc3f8563e80bb9232582f102d1338f73e` |
| native claim tool | `.../native-tools/target/release/zkpdf-native-tools` (host build of zkPDF's own `pdf-utils` crates) |

Every raw run row carries `elf_sha256` in its `config` JSON.

## Data

| Artifact | sha256 | Notes |
|---|---|---|
| `data/manifests/d1.csv` | `3fe4ed59a865cab4cedc41c217d3d38f75f1a31cfdaab2d8acb33ccc49ff1dfb` | 3,240-config D1 grid, committed at `ee14bd0` |
| `data/manifests/c2-d1-sample.csv` | `b8c13b6be720d9f0dc804de6754d3b3471e0921d80824e3ba4c40299af0ff0e1` | 300-config stratified sample, seed 20261128 |
| `data/manifests/d2.csv` | `a667e3f0371e15fac2917eb2aaa7136becab96724cae6d4098bd0116e6376087` | 198 collection rows |
| `data/manifests/c2-d2-docs.csv` | `3d15edcedbf7d0b56c7e66f92fb00258ec0c47b995b8c61693d68961ef4e52f2` | 171 unique D2 documents (first row per sha256) |
| `data/manifests/c2-claims.csv` | `aaa45e340502b435f63e5aa02ff578249a62ae2e66d40b6d9b93a9db07c097e4` | claim / reject class per candidate |

PDF bytes are not committed (git-ignored). Resolution:

- D1: the manifest's 3,240 PDFs are split across two read-only worktrees. 1,800 files in
  `/home/andrew/bzd-wt/data-p2-d1-generator/data/generated/d1` and 1,440 in
  `/home/andrew/bzd-wt/data-p3-d3-attack-corpus/data/generated/d1` match the manifest sha256.
  The other 1,440 files in the P2 worktree were regenerated after the manifest was written and do
  **not** match; `native_claims.py` resolves each config by hash across both roots. The committed
  sample was resolved this way (300/300 hash matches).
- D2: `/home/andrew/bzd-wt/data-p4-d2-public-corpus/data/d2-public/files/<doc_id>.pdf`; all 171
  unique docs match `d2.csv` sha256 and size.

## Seed

D1 sample and model split: 20261128. Bootstrap resamples: `numpy.random.default_rng(20261128)`,
2000 draws for H1′ bands and size bins, 500 for Huber coefficient CIs.
