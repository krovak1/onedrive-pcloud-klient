# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: ODBRAND=onedrive|pcloud pyinstaller --noconfirm packaging/windows/app.spec
import os
from pathlib import Path

BRAND = os.environ.get("ODBRAND", "onedrive")
CMD = {"onedrive": "onedrive-klient", "pcloud": "pcloud-klient"}[BRAND]
LAUNCHER = {"onedrive": "onedrive-native.py", "pcloud": "pcloud-klient.py"}[BRAND]

ROOT = Path(SPECPATH).resolve().parent.parent

a = Analysis(
    [str(ROOT / "src" / LAUNCHER)],
    pathex=[str(ROOT / "src")],
    hiddenimports=["odbrand", "odapp", "odcore", "odpcloud", "odwidgets", "odpages", "send2trash"],
    datas=[],
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=CMD,
    console=False,
    icon=str(ROOT / "assets" / f"{CMD}.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=CMD)
