#!/usr/bin/env bash
# Build the E7a native harness against a candidate's pdf-utils/core crate.
# Usage: build_harness.sh <name> <path-to-core-crate>
# Build output goes to experiments/e7c/build/<name> (gitignored).
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
NAME=${1:?name}
CORE=${2:?path to pdf-utils/core}
OUT="$ROOT/experiments/e7c/build/$NAME"
mkdir -p "$OUT/src"
cp "$ROOT/experiments/e7-poc/harness/src/main.rs" "$OUT/src/main.rs"
cat > "$OUT/Cargo.toml" <<EOF
[package]
name = "e7c-$NAME-harness"
version = "0.1.0"
edition = "2021"

[dependencies]
zkpdf-core = { package = "core", path = "$CORE" }

[profile.release]
debug = false
EOF
cargo build --release --manifest-path "$OUT/Cargo.toml"
