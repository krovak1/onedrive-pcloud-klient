# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: pyinstaller --noconfirm packaging/windows/onedrive-klient.spec
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent.parent

a = Analysis(
    [str(ROOT / "src" / "onedrive-native.py")],
    pathex=[str(ROOT / "src")],
    hiddenimports=["odcore", "odpcloud", "odwidgets", "odpages", "send2trash"],
    datas=[],
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="onedrive-klient",
    console=False,
    icon=str(ROOT / "assets" / "onedrive-klient.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="onedrive-klient")
