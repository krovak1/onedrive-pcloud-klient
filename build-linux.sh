#!/usr/bin/env bash
# Sestaví všechny balíčky pro Linux do složky dist/ pro OBĚ aplikace (OneDrive Klient a pCloud Klient):
# DEB, RPM, SRPM pluginu pro Dolphin, tarball pluginu a zdrojový tarball.
# Vyžaduje: dpkg-deb a rpmbuild (na Fedoře: sudo dnf install rpm-build dpkg; na Debianu/Ubuntu: sudo apt install rpm).
# Použití: build-linux.sh [výstupní složka]
set -euo pipefail
cd "$(dirname "$0")"
OUT="${1:-dist}"; mkdir -p "$OUT"
for b in onedrive pcloud; do
  bash packaging/deb/build-deb.sh "$b" "$OUT"
  bash packaging/rpm/build-rpm.sh "$b" "$OUT"
done
VER="$(tr -d '[:space:]' < VERSION)"
tar -czf "$OUT/onedrive-pcloud-klient-$VER-src.tar.gz" --exclude='./dist' --exclude='./dist-win' --exclude='./build-win' \
  --exclude='__pycache__' --exclude='./.venv*' --transform "s,^\.,onedrive-pcloud-klient-$VER," .
echo
echo "Balíčky:"; ls -1 "$OUT"
echo
echo "Pluginy pro Dolphin se překládají na cílovém stroji (pro OneDrive i pCloud zvlášť):"
echo "  Fedora:        rpmbuild --rebuild $OUT/onedrive-klient-dolphin-*.src.rpm   (a pcloud-klient-dolphin-*.src.rpm)"
echo "  Kubuntu/neon:  bash packaging/deb/build-dolphin-deb.sh onedrive   (nebo pcloud)"
echo "  Arch/Manjaro:  bash packaging/arch/build-arch.sh onedrive --dolphin   (nebo pcloud)"
