#!/usr/bin/env bash
# Source this file before building or running anything for P1:
#   . experiments/p1-zkpdf-baseline/env.sh
#
# Everything lives in user space (no sudo, no rc-file edits):
#   - rustup stable + zkPDF's pinned 1.87.0     -> ~/.cargo, ~/.rustup
#   - SP1 v5.0.0 (cargo-prove, `succinct` rustc) -> ~/.sp1
#   - native C toolchain (gcc 14.4), Go 1.24.13, make, cmake -> conda env `p1-build`
#     (host has binutils + libc headers but no cc/gcc/make/cmake/go)
#   - libclang 18 comes from the system (/usr/lib/llvm-18) for bindgen
# Paths and versions are pinned in PINS.md.

source "$HOME/miniconda3/etc/profile.d/conda.sh"
conda activate p1-build

export PATH="$HOME/.cargo/bin:$HOME/.sp1/bin:$HOME/.nargo/bin:$HOME/.bb:$PATH"

# Rust host builds: use the conda gcc as linker/C compiler (no system `cc`).
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=x86_64-conda-linux-gnu-gcc
export CC_x86_64_unknown_linux_gnu=x86_64-conda-linux-gnu-gcc
export CXX_x86_64_unknown_linux_gnu=x86_64-conda-linux-gnu-c++

# bindgen (sp1-recursion-gnark-ffi build script) needs libclang.
export LIBCLANG_PATH=/usr/lib/llvm-18/lib
# The system libclang has no builtin headers (no /usr/lib/llvm-18/lib/clang); point bindgen at
# the conda GCC one for <stddef.h> (only needed by the `native-gnark` build).
export BINDGEN_EXTRA_CLANG_ARGS="-I$CONDA_PREFIX/lib/gcc/x86_64-conda-linux-gnu/14.4.0/include"

# Go (sp1-recursion-gnark-ffi: `go build -buildmode=c-archive` for the Groth16/PLONK wrap).
# Keep Go's caches inside the SP1 toolchain dir and never auto-download another toolchain.
export GOTOOLCHAIN=local
export GOPATH="$HOME/.sp1/gopath"
export GOCACHE="$HOME/.sp1/gocache"

# Never talk to the Succinct Prover Network from this shell.
export SP1_PROVER=cpu
unset NETWORK_PRIVATE_KEY
