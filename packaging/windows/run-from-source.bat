@echo off
rem Spusti aplikaci primo ze zdrojovych kodu (bez instalace). Vyzaduje Python 3.10+.
cd /d "%~dp0\..\.."
if not exist .venv-run (
  python -m venv .venv-run
)
call .venv-run\Scripts\activate.bat
pip install -q -r src\requirements-windows.txt
python src\onedrive-native.py %*
