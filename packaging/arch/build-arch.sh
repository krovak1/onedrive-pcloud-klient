#!/usr/bin/env bash
# Sestaví balíčky pro Arch / Manjaro (makepkg). Použití: build-arch.sh [--dolphin]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VER="$(tr -d '[:space:]' < "$ROOT/VERSION")"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
mkdir -p "$ROOT/dist"
if [ "${1:-}" = "--dolphin" ]; then
  P="onedrive-klient-dolphin-$VER"; mkdir "$W/$P"
  cp "$ROOT/dolphin/CMakeLists.txt" "$ROOT/dolphin/onedriveoverlay.cpp" "$ROOT/dolphin/onedriveoverlay.json" "$W/$P/"
  tar -C "$W" -czf "$W/$P.tar.gz" "$P"; rm -rf "$W/$P"
  sed "s/@VERSION@/$VER/g" "$ROOT/packaging/arch/PKGBUILD-dolphin" > "$W/PKGBUILD"
else
  cp "$ROOT"/src/*.py "$ROOT/src/install-dolphin-plugin.sh" "$ROOT"/packaging/linux/* "$ROOT/assets/onedrive-klient.svg" \
     "$ROOT/assets/onedrive-klient.png" "$ROOT/dolphin/CMakeLists.txt" "$ROOT/dolphin/onedriveoverlay.cpp" \
     "$ROOT/dolphin/onedriveoverlay.json" "$W/"
  sed "s/@VERSION@/$VER/g" "$ROOT/packaging/arch/PKGBUILD" > "$W/PKGBUILD"
fi
( cd "$W" && makepkg -f --nodeps --skipinteg )
cp "$W"/*.pkg.tar.* "$ROOT/dist/"
echo "Hotovo, balíček je v $ROOT/dist"
