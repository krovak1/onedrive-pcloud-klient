#!/usr/bin/env bash
# Spustí aplikaci přímo ze zdrojových kódů (bez instalace). Vyžaduje python3-pyqt6 a python3-pyqt6-webengine.
cd "$(dirname "$0")"
exec python3 src/onedrive-native.py "$@"
