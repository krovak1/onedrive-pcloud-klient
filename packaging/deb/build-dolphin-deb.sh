#!/usr/bin/env bash
# Přeloží plugin pro Dolphin (overlay ikony) a zabalí ho do .deb. Spouští se na Kubuntu / KDE neon / Debian s KF6.
# Použití: build-dolphin-deb.sh [--no-deps] [výstupní složka]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VER="$(tr -d '[:space:]' < "$ROOT/VERSION")"
DEPS=1; if [ "${1:-}" = "--no-deps" ]; then DEPS=0; shift; fi
OUT="${1:-$ROOT/dist}"; mkdir -p "$OUT"
if [ "$DEPS" = 1 ]; then sudo apt install -y cmake extra-cmake-modules g++ qt6-base-dev libkf6kio-dev; fi
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
cmake -S "$ROOT/dolphin" -B "$W/build" -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release
cmake --build "$W/build" -j"$(nproc)"
ARCH="$(dpkg --print-architecture)"; PKG="$W/pkg"
DESTDIR="$PKG" cmake --install "$W/build"
mkdir -p "$PKG/DEBIAN"
cat > "$PKG/DEBIAN/control" <<CTRL
Package: onedrive-klient-dolphin
Version: $VER
Section: net
Priority: optional
Architecture: $ARCH
Depends: onedrive-klient, dolphin
Maintainer: Marek Chromý <noreply@example.com>
Description: Overlay ikony stavu OneDrive v Dolphinu
 Plugin KOverlayIconPlugin zobrazující stav synchronizace OneDrive.
CTRL
dpkg-deb --root-owner-group --build "$PKG" "$OUT/onedrive-klient-dolphin_${VER}_${ARCH}.deb" >/dev/null
echo "Hotovo: $OUT/onedrive-klient-dolphin_${VER}_${ARCH}.deb"
