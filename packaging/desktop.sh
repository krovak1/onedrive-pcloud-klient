#!/bin/bash
set -euo pipefail
out=${1:-dist}
mkdir -p "$out"
for t in rpm deb; do
  nfpm package -f packaging/nfpm.yaml -p "$t" -t "$out/GDrive-Klient-1.0.0-beta.1.$t"
done
