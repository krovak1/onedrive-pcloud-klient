#!/usr/bin/env bash
# Spustí testy jádra proti simulovanému Microsoft Graph / OAuth serveru (bez internetu a bez účtu).
set -euo pipefail
cd "$(dirname "$0")"
python3 -B tests/test_odcore.py
