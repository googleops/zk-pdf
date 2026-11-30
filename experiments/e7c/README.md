# E7c — binding review and runs

Reproduce the pinned candidates, then build/run the native harnesses.

```bash
export PATH=$HOME/.cargo/bin:$HOME/miniconda3/envs/p1-build/bin:$PATH
export CC=x86_64-conda-linux-gnu-gcc CXX=x86_64-conda-linux-gnu-g++
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=x86_64-conda-linux-gnu-gcc

mkdir -p experiments/e7c/vendor && cd experiments/e7c/vendor
clone() { git clone -q --depth 1 "https://github.com/$1.git" "$2" && git -C "$2" checkout -q "$3"; }
clone zkpdf-initiative/zkpdf zkpdf-initiative 34b657e36e92a16a5e0e1c2d3498aaed2fa09f5e
clone ProjectZKM/zkpdf projectzkm-zkpdf f35755ba6e1a0f9d48caa9fc49f60588152e5b2b
clone kushmanmb-org/kushmanmb kushmanmb d09fe073dc12447939fa4eb8f0741d3f6afde0d8
clone YadlaMani/wisk wisk 62f20956d69dbd0b02a7250aaad18e40d46fad4c
clone zkpdf-initiative/zkpdf-ziren zkpdf-ziren 170b6b9496d0b49292b637084f86ee783d82ab25
clone zkpdf-initiative/airbender-zkpdf-poc airbender-zkpdf-poc 6dd464590adc250a5bde0c7e67260a0c2b0c0d3c
clone zkpdf-initiative/zkpdf-template zkpdf-template 1996579b6120d6e4fb68890aa8a0b6c1b014c7c2
clone zkpdf-initiative/zkpdfcredora zkpdfcredora 3df2ad00b277a79b7178d60014328a423da3a036
clone trionlabs/inkognito inkognito a830d28535b45ac4a5751a8aa49c1ed4a3c374ce
clone yamancan/ultratokenizer ultratokenizer 2edabdbd14c800fc4866778c2864bbb21231067f
git clone -q --depth 1 --branch v1.0.0 https://github.com/anon-aadhaar/anon-aadhaar.git anon-aadhaar-v1
cd -
```

Build and run (from the repository root):

```bash
for n in zkpdf-initiative projectzkm-zkpdf wisk kushmanmb; do
  ./experiments/e7c/build_harness.sh "$n" "$PWD/experiments/e7c/vendor/$n/pdf-utils/core"
  python3 experiments/e7c/run_binding.py --system "$n" \
    --harness "experiments/e7c/build/$n/target/release/e7c-$n-harness" \
    --mode offset --out "results/raw/e7c/$n.csv" --workers 16
done

cargo build --release --manifest-path experiments/e7c/harness-ziren/Cargo.toml
python3 experiments/e7c/run_binding.py --system ziren \
  --harness experiments/e7c/harness-ziren/target/release/e7c-ziren-harness \
  --mode contains --out results/raw/e7c/ziren.csv --workers 16

cargo build --release --manifest-path experiments/e7c/harness-coverage/Cargo.toml
python3 experiments/e7c/run_binding.py --system ultratokenizer \
  --harness experiments/e7c/harness-coverage/target/release/e7c-coverage-harness \
  --mode coverage --fingerprint cef57be1a0783e1f3fe740f49448a488d871ea4f0d6f906cbff9cae676c056bb \
  --out results/raw/e7c/ultratokenizer.csv --workers 16

python3 experiments/e7c/summarize.py
(cd experiments/e7c/vendor/ultratokenizer && cargo test --release \
  --manifest-path proofs/pdf-evidence/Cargo.toml)
```

The fingerprint is SHA-256 over the D3 issuer's SPKI DER
(`data/generated/pki/issuer-rsa2048.pem`). Results and the analysis are in
`experiments/e7c/binding-matrix.md` and `logs/e7c-report.md`; `vendor/` and
`build/` are gitignored.
