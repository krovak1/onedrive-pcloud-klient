#!/usr/bin/env bash
# Sestaví noarch RPM aplikace a SRPM pluginu pro Dolphin (+ tarball pluginu).
# Použití: build-rpm.sh onedrive|pcloud [výstupní složka]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
load_brand "${1:?použití: build-rpm.sh onedrive|pcloud [výstupní složka]}"
OUT="${2:-$ROOT/dist}"; mkdir -p "$OUT"
TOP="$(mktemp -d)"; trap 'rm -rf "$TOP"' EXIT
mkdir -p "$TOP/SOURCES" "$TOP/SPECS" "$TOP/BUILD" "$TOP/RPMS" "$TOP/SRPMS"
A="$CMD-$VER"; stage_app "$TOP/$A"
tar -C "$TOP" -czf "$TOP/SOURCES/$A.tar.gz" "$A"
P="$CMD-dolphin-$VER"; dolphin_sources "$TOP/$P"
tar -C "$TOP" -czf "$TOP/SOURCES/$P.tar.gz" "$P"
render "$ROOT/packaging/rpm/app.spec.in" "$TOP/SPECS/$CMD.spec"
render "$ROOT/packaging/rpm/dolphin.spec.in" "$TOP/SPECS/$CMD-dolphin.spec"
rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/$CMD.spec" >/dev/null
rpmbuild --define "_topdir $TOP" -bs "$TOP/SPECS/$CMD-dolphin.spec" >/dev/null
cp "$TOP"/RPMS/noarch/*.rpm "$TOP"/SRPMS/*.src.rpm "$TOP/SOURCES/$P.tar.gz" "$OUT/"
echo "Hotovo v: $OUT"
