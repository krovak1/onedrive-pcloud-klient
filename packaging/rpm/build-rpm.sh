#!/usr/bin/env bash
# Sestaví noarch RPM aplikace a SRPM pluginu pro Dolphin (+ tarball pluginu). Použití: build-rpm.sh [výstupní složka]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VER="$(tr -d '[:space:]' < "$ROOT/VERSION")"
OUT="${1:-$ROOT/dist}"; mkdir -p "$OUT"
TOP="$(mktemp -d)"; trap 'rm -rf "$TOP"' EXIT
mkdir -p "$TOP/SOURCES" "$TOP/SPECS" "$TOP/BUILD" "$TOP/RPMS" "$TOP/SRPMS"
cp "$ROOT"/src/*.py "$ROOT/src/install-dolphin-plugin.sh" "$ROOT"/packaging/linux/* "$ROOT/assets/onedrive-klient.svg" \
   "$ROOT/assets/onedrive-klient.png" "$ROOT/dolphin/CMakeLists.txt" "$ROOT/dolphin/onedriveoverlay.cpp" \
   "$ROOT/dolphin/onedriveoverlay.json" "$TOP/SOURCES/"
P="onedrive-klient-dolphin-$VER"
mkdir "$TOP/$P"
cp "$ROOT/dolphin/CMakeLists.txt" "$ROOT/dolphin/onedriveoverlay.cpp" "$ROOT/dolphin/onedriveoverlay.json" "$TOP/$P/"
tar -C "$TOP" -czf "$TOP/SOURCES/$P.tar.gz" "$P"
for s in onedrive-klient onedrive-klient-dolphin; do
  sed "s/@VERSION@/$VER/g" "$ROOT/packaging/rpm/$s.spec" > "$TOP/SPECS/$s.spec"
done
rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/onedrive-klient.spec" >/dev/null
rpmbuild --define "_topdir $TOP" -bs "$TOP/SPECS/onedrive-klient-dolphin.spec" >/dev/null
cp "$TOP"/RPMS/noarch/*.rpm "$TOP"/SRPMS/*.src.rpm "$TOP/SOURCES/$P.tar.gz" "$OUT/"
echo "Hotovo v: $OUT"
