#!/usr/bin/env bash
# Toolchain for the SPDF workspace. Installs nothing: it reuses the P1 user-space toolchain
# (rustup 1.87.0 via spdf/rust-toolchain, SP1 v5.0.0 in ~/.sp1, conda env p1-build for cc/go).
#   . experiments/c3-spdf/env.sh
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$HERE/../p1-zkpdf-baseline/env.sh"
