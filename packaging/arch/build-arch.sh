#!/usr/bin/env bash
# Sestaví balíčky pro Arch / Manjaro (makepkg). Použití: build-arch.sh onedrive|pcloud [--dolphin]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
load_brand "${1:?použití: build-arch.sh onedrive|pcloud [--dolphin]}"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
mkdir -p "$ROOT/dist"
if [ "${2:-}" = "--dolphin" ]; then
  P="$CMD-dolphin-$VER"; dolphin_sources "$W/$P"
  tar -C "$W" -czf "$W/$P.tar.gz" "$P"; rm -rf "$W/$P"
  render "$ROOT/packaging/arch/PKGBUILD-dolphin.in" "$W/PKGBUILD"
else
  A="$CMD-$VER"; stage_app "$W/$A"
  tar -C "$W" -czf "$W/$A.tar.gz" "$A"; rm -rf "$W/$A"
  render "$ROOT/packaging/arch/PKGBUILD.in" "$W/PKGBUILD"
fi
( cd "$W" && makepkg -f --nodeps --skipinteg )
cp "$W"/*.pkg.tar.* "$ROOT/dist/"
echo "Hotovo, balíček je v $ROOT/dist"
