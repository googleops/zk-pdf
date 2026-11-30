#!/usr/bin/env bash
# Fetch the SP1 v5.0.0 Groth16 wrap circuit artifact into ~/.sp1/circuits/groth16/v5.0.0.
#
# sp1-sdk's own installer (sp1-sdk-5.0.4/src/install.rs) downloads
#   https://sp1-circuits.s3-us-east-2.amazonaws.com/v5.0.0-groth16.tar.gz   (3,025,985,400 bytes)
# with a single non-resumable reqwest stream into a temp file and then runs
#   tar -Pxzf <file> -C ~/.sp1/circuits/groth16/v5.0.0
# On this host a single connection gets ~0.2 MB/s (measured 2026-11-28: 2.96 MB in 15 s), i.e.
# ~4.3 h for one attempt with no resume. This script does the same download in N parallel,
# individually resumable byte-range parts and then extracts exactly like the installer, so the
# prover finds the artifacts and skips its download (keeping it out of measured wall times).
#
# Usage: experiments/p1-zkpdf-baseline/fetch_groth16_artifact.sh [NPARTS]
set -uo pipefail

VERSION=v5.0.0
URL="https://sp1-circuits.s3-us-east-2.amazonaws.com/${VERSION}-groth16.tar.gz"
EXPECTED_SIZE=3025985400          # Content-Length seen on 2026-11-28
WORK="$HOME/.sp1/circuits/_downloads/${VERSION}-groth16"
DEST="$HOME/.sp1/circuits/groth16/${VERSION}"
NPARTS="${1:-32}"

mkdir -p "$WORK"
remote_size=$(curl -sSI --max-time 60 "$URL" | tr -d '\r' | awk 'tolower($1)=="content-length:" {print $2}')
if [ "${remote_size:-0}" != "$EXPECTED_SIZE" ]; then
  echo "unexpected Content-Length '$remote_size' (pinned $EXPECTED_SIZE); refusing" >&2
  exit 2
fi

part_size=$(( (EXPECTED_SIZE + NPARTS - 1) / NPARTS ))
fetch_part() {
  local i=$1 s=$(( $1 * part_size )) e=$(( $1 * part_size + part_size - 1 ))
  [ "$e" -ge "$EXPECTED_SIZE" ] && e=$(( EXPECTED_SIZE - 1 ))
  local want=$(( e - s + 1 )) f="$WORK/part$(printf '%03d' "$i")" cur tries=0
  while :; do
    cur=$(stat -c %s "$f" 2>/dev/null || echo 0)
    [ "$cur" -ge "$want" ] && break
    tries=$(( tries + 1 ))
    if [ "$tries" -gt 200 ]; then echo "part $i: giving up after $tries tries" >&2; return 1; fi
    curl -sS --max-time 1200 --connect-timeout 30 --range "$(( s + cur ))-$e" "$URL" >> "$f" 2>>"$WORK/part$(printf '%03d' "$i").err" || sleep 3
  done
  echo "part $i complete ($want bytes, $tries tries)"
}

for i in $(seq 0 $(( NPARTS - 1 ))); do
  fetch_part "$i" &
done
wait

TAR="$WORK/${VERSION}-groth16.tar.gz"
if [ ! -f "$TAR" ] || [ "$(stat -c %s "$TAR")" -ne "$EXPECTED_SIZE" ]; then
  : > "$TAR.part"
  for i in $(seq 0 $(( NPARTS - 1 ))); do cat "$WORK/part$(printf '%03d' "$i")" >> "$TAR.part"; done
  mv "$TAR.part" "$TAR"
fi
got=$(stat -c %s "$TAR")
echo "tarball size: $got (expected $EXPECTED_SIZE)"
[ "$got" -eq "$EXPECTED_SIZE" ] || { echo "size mismatch" >&2; exit 3; }
gzip -t "$TAR" || { echo "gzip integrity check failed" >&2; exit 4; }
echo "sha256: $(sha256sum "$TAR" | cut -d' ' -f1)"

# Same extraction as sp1-sdk install.rs (the empty dir left by an interrupted installer run is
# removed first, otherwise the SDK would treat it as installed).
if [ -d "$DEST" ] && [ -z "$(ls -A "$DEST")" ]; then rmdir "$DEST"; fi
mkdir -p "$DEST"
tar -Pxzf "$TAR" -C "$DEST" || { echo "tar failed" >&2; exit 5; }
ls -la "$DEST"
echo "installed to $DEST"
