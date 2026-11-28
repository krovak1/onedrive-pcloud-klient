#!/usr/bin/env bash
# Sestaví onedrive-klient_<verze>_all.deb   (použití: build-deb.sh [výstupní složka])
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VER="$(tr -d '[:space:]' < "$ROOT/VERSION")"
OUT="${1:-$ROOT/dist}"; mkdir -p "$OUT"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
D="$W/onedrive-klient_${VER}_all"
install -d "$D/DEBIAN" "$D/usr/bin" "$D/usr/share/onedrive-klient" "$D/usr/share/applications" \
  "$D/usr/share/kio/servicemenus" "$D/usr/share/icons/hicolor/scalable/apps" "$D/usr/share/icons/hicolor/512x512/apps"
install -m755 "$ROOT/packaging/linux/onedrive-klient" "$D/usr/bin/onedrive-klient"
install -m644 "$ROOT"/src/*.py "$D/usr/share/onedrive-klient/"
install -m755 "$ROOT/src/install-dolphin-plugin.sh" "$D/usr/share/onedrive-klient/"
install -d "$D/usr/share/onedrive-klient/dolphin"
install -m644 "$ROOT/dolphin/CMakeLists.txt" "$ROOT/dolphin/onedriveoverlay.cpp" "$ROOT/dolphin/onedriveoverlay.json" \
  "$D/usr/share/onedrive-klient/dolphin/"
install -m644 "$ROOT/packaging/linux/onedrive-klient.desktop" "$D/usr/share/applications/"
install -m755 "$ROOT/packaging/linux/onedrive-servicemenu.desktop" "$D/usr/share/kio/servicemenus/onedrive-klient.desktop"
install -m644 "$ROOT/assets/onedrive-klient.svg" "$D/usr/share/icons/hicolor/scalable/apps/"
install -m644 "$ROOT/assets/onedrive-klient.png" "$D/usr/share/icons/hicolor/512x512/apps/"
cat > "$D/DEBIAN/control" <<CTRL
Package: onedrive-klient
Version: $VER
Section: net
Priority: optional
Architecture: all
Homepage: https://github.com/krovak1/onedrive-klient
Depends: python3, python3-pyqt6, python3-pyqt6.qtwebengine
Recommends: wl-clipboard, xdg-utils, libnotify-bin, libglib2.0-bin
Suggests: onedrive-klient-dolphin
Replaces: onedrive-klient (<< $VER)
Maintainer: Marek Chromý <noreply@example.com>
Description: Samostatný OneDrive klient s moderním GUI
 Vlastní OAuth2 přihlášení přímo v okně aplikace, obousměrná synchronizace
 přes Microsoft Graph, přehled, průběh přenosů, historie a logy.
CTRL
dpkg-deb --root-owner-group --build "$D" "$OUT/onedrive-klient_${VER}_all.deb" >/dev/null
echo "Hotovo: $OUT/onedrive-klient_${VER}_all.deb"
