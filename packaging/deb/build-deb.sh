#!/usr/bin/env bash
# Sestaví <cmd>_<verze>_all.deb   (použití: build-deb.sh onedrive|pcloud [výstupní složka])
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
load_brand "${1:?použití: build-deb.sh onedrive|pcloud [výstupní složka]}"
OUT="${2:-$ROOT/dist}"; mkdir -p "$OUT"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
D="$W/${CMD}_${VER}_all"
stage_app "$D"
install -d "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<CTRL
Package: $CMD
Version: $VER
Section: net
Priority: optional
Architecture: all
Homepage: https://github.com/krovak1/onedrive-pcloud-klient
Depends: python3, python3-pyqt6, python3-pyqt6.qtsvg, python3-pyqt6.qtwebengine
Recommends: wl-clipboard, xdg-utils, libnotify-bin, libglib2.0-bin
Suggests: $CMD-dolphin
Maintainer: Marek Chromý <noreply@example.com>
Description: $SUMMARY
 $DESC
CTRL
dpkg-deb --root-owner-group --build "$D" "$OUT/${CMD}_${VER}_all.deb" >/dev/null
echo "Hotovo: $OUT/${CMD}_${VER}_all.deb"
