#!/usr/bin/env bash
# Přeloží a nainstaluje volitelný plugin pro Dolphin (overlay ikony). Spouští se jako root (z aplikace přes pkexec).
# Použití: install-dolphin-plugin.sh [složka-se-zdrojáky-pluginu]
set -euo pipefail
SRC="${1:-$(cd "$(dirname "$0")" && pwd)/dolphin}"
[ -f "$SRC/CMakeLists.txt" ] || { echo "Chyba: zdrojové soubory pluginu nenalezeny v $SRC"; exit 3; }

echo "== Instalace pluginu pro Dolphin =="
echo "== Instaluji potřebné balíčky pro překlad =="
if command -v dnf >/dev/null 2>&1; then
  dnf install -y cmake extra-cmake-modules gcc-c++ qt6-qtbase-devel kf6-kio-devel
elif command -v apt-get >/dev/null 2>&1; then
  apt-get update
  apt-get install -y cmake extra-cmake-modules g++ qt6-base-dev libkf6kio-dev
elif command -v pacman >/dev/null 2>&1; then
  pacman -S --needed --noconfirm cmake extra-cmake-modules gcc kio
elif command -v zypper >/dev/null 2>&1; then
  zypper --non-interactive install cmake extra-cmake-modules gcc-c++ qt6-base-devel kf6-kio-devel
else
  echo "Chyba: nepodporovaný správce balíčků (podporováno: dnf, apt, pacman, zypper)."
  exit 2
fi

W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
echo "== Překládám plugin =="
cmake -S "$SRC" -B "$W/build" -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release
cmake --build "$W/build" -j"$(nproc)"
echo "== Instaluji plugin =="
cmake --install "$W/build"
echo "== Hotovo. Restartuj Dolphin. =="
