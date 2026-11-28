#!/usr/bin/env bash
# Spustí testy jádra proti simulovanému Microsoft Graph / OAuth serveru (bez internetu a bez účtu).
set -euo pipefail
cd "$(dirname "$0")"
python3 -B tests/test_odcore.py
python3 -B tests/test_pcloud.py
# zkouška GUI (potřebuje PyQt6; bez něj se přeskočí)
if python3 -c "import PyQt6.QtWidgets" 2>/dev/null; then
  QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --disable-gpu" QT_QPA_PLATFORM=offscreen python3 -B tests/test_gui_pcloud.py
fi
# logika overlay ikon pro Průzkumníka (přeloží se nativně na Linuxu)
if command -v g++ >/dev/null 2>&1; then
  g++ -std=c++17 -Wall -o /tmp/overlay-logic-test explorer/test_logic.cpp && /tmp/overlay-logic-test
fi
