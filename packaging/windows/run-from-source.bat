@echo off
rem Spusti aplikaci primo ze zdrojovych kodu (bez instalace). Vyzaduje Python 3.10+.
rem Pouziti: run-from-source.bat [onedrive|pcloud]
cd /d "%~dp0\..\.."
if not exist .venv-run (
  python -m venv .venv-run
)
call .venv-run\Scripts\activate.bat
pip install -q -r src\requirements-windows.txt
if "%~1"=="pcloud" (
  python src\pcloud-klient.py
) else (
  python src\onedrive-native.py
)
