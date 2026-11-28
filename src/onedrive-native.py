#!/usr/bin/env python3
"""OneDrive Klient – spouštěč."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import odbrand  # noqa: E402

odbrand.use("onedrive")
import odapp  # noqa: E402

if __name__ == "__main__":
    odapp.main()
