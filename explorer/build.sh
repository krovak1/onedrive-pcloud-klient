#!/usr/bin/env bash
# Přeloží overlay DLL pro Průzkumníka (64bit) pro obě aplikace – cross-překlad na Linuxu (apt install mingw-w64).
# Výsledek: explorer/bin/<onedrive|pcloud>/<plugin>.dll a společné ikony explorer/bin/overlay-*.ico
set -euo pipefail
cd "$(dirname "$0")"
g++ -std=c++17 -Wall -o /tmp/overlay-logic-test test_logic.cpp && /tmp/overlay-logic-test
mkdir -p bin
cp ../assets/overlay-*.ico bin/
for b in onedrive:onedriveoverlay pcloud:pcloudoverlay; do
  brand="${b%%:*}"; name="${b##*:}"
  mkdir -p "bin/$brand"
  x86_64-w64-mingw32-g++ -shared -O2 -std=c++17 -Wall -DUNICODE -D_UNICODE \
    -DBRAND_HEADER="\"brand_$brand.h\"" overlay.cpp overlay.def -o "bin/$brand/$name.dll" \
    -static -static-libgcc -static-libstdc++ -s -lole32 -luuid -ladvapi32 -lshell32 -lshlwapi
  echo "OK: bin/$brand/$name.dll"
done
