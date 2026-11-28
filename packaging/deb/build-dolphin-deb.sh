#!/usr/bin/env bash
# Přeloží plugin pro Dolphin (overlay ikony) a zabalí ho do .deb. Spouští se na Kubuntu / KDE neon / Debian s KF6.
# Použití: build-dolphin-deb.sh onedrive|pcloud [--no-deps] [výstupní složka]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
load_brand "${1:?použití: build-dolphin-deb.sh onedrive|pcloud [--no-deps] [výstupní složka]}"; shift
DEPS=1; if [ "${1:-}" = "--no-deps" ]; then DEPS=0; shift; fi
OUT="${1:-$ROOT/dist}"; mkdir -p "$OUT"
if [ "$DEPS" = 1 ]; then sudo apt install -y cmake extra-cmake-modules g++ qt6-base-dev libkf6kio-dev; fi
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
cmake -S "$ROOT/$DOLPHIN_DIR" -B "$W/build" -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release
cmake --build "$W/build" -j"$(nproc)"
ARCH="$(dpkg --print-architecture)"; PKG="$W/pkg"
DESTDIR="$PKG" cmake --install "$W/build"
mkdir -p "$PKG/DEBIAN"
cat > "$PKG/DEBIAN/control" <<CTRL
Package: $CMD-dolphin
Version: $VER
Section: net
Priority: optional
Architecture: $ARCH
Depends: $CMD, dolphin
Maintainer: Marek Chromý <noreply@example.com>
Description: $DOLPHIN_SUMMARY
 Plugin KOverlayIconPlugin zobrazující stav synchronizace ($SERVICE) v ikonách souborů v Dolphinu.
CTRL
dpkg-deb --root-owner-group --build "$PKG" "$OUT/${CMD}-dolphin_${VER}_${ARCH}.deb" >/dev/null
echo "Hotovo: $OUT/${CMD}-dolphin_${VER}_${ARCH}.deb"
