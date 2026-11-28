#!/usr/bin/env bash
# Sestaví všechny balíčky pro Linux do složky dist/ (DEB, RPM, SRPM pluginu pro Dolphin, tarball pluginu).
# Vyžaduje: dpkg-deb a rpmbuild (na Fedoře: sudo dnf install rpm-build dpkg; na Debianu/Ubuntu: sudo apt install rpm).
set -euo pipefail
cd "$(dirname "$0")"
OUT="${1:-dist}"; mkdir -p "$OUT"
bash packaging/deb/build-deb.sh "$OUT"
bash packaging/rpm/build-rpm.sh "$OUT"
# zdrojový balíček (všechny zdrojové kódy v Pythonu, skripty, specy, plugin)
VER="$(tr -d '[:space:]' < VERSION)"
tar -czf "$OUT/onedrive-klient-$VER-src.tar.gz" --exclude='./dist' --exclude='./dist-win' --exclude='./build-win' \
  --exclude='__pycache__' --exclude='./.venv*' --transform "s,^\.,onedrive-klient-$VER," .
echo
echo "Balíčky:"; ls -1 "$OUT"
echo
echo "Plugin pro Dolphin se překládá na cílovém stroji:"
echo "  Fedora:        rpmbuild --rebuild $OUT/onedrive-klient-dolphin-*.src.rpm"
echo "  Kubuntu/neon:  bash packaging/deb/build-dolphin-deb.sh"
echo "  Arch/Manjaro:  bash packaging/arch/build-arch.sh --dolphin"
