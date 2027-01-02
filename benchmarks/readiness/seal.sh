#!/bin/sh
# Rewrite the release manifest and print its pin.
set -eu
cd "$(dirname "$0")"
find . -type f ! -name 'SHA256SUMS*' ! -path '*/__pycache__/*' -print | sed 's#^\./##' | LC_ALL=C sort | while IFS= read -r name; do sha256sum -- "$name"; done > SHA256SUMS.new
mv SHA256SUMS.new SHA256SUMS
sha256sum SHA256SUMS | cut -d ' ' -f1
