#!/usr/bin/env bash
# Spustí aplikaci přímo ze zdrojových kódů (bez instalace). Vyžaduje python3-pyqt6 a python3-pyqt6-webengine.
# Použití: run-from-source.sh [onedrive|pcloud] [přepínače]      (výchozí je onedrive)
cd "$(dirname "$0")"
APP=onedrive-native
if [ "${1:-}" = "pcloud" ]; then APP=pcloud-klient; shift; elif [ "${1:-}" = "onedrive" ]; then shift; fi
exec python3 "src/$APP.py" "$@"
