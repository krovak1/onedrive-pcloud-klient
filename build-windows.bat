@echo off
rem Sestaví OneDrive Klient pro Windows: aplikace (PyInstaller), přenosný zip a instalátor (NSIS, pokud je nainstalován).
setlocal
cd /d "%~dp0"
set /p VERSION=<VERSION
echo === OneDrive Klient %VERSION% - sestaveni pro Windows ===
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.10+ nenalezen. Nainstaluj ho z python.org a zaskrtni "Add python.exe to PATH".
  exit /b 1
)
if not exist .venv-win (
  python -m venv .venv-win
  if errorlevel 1 exit /b 1
)
call .venv-win\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r src\requirements-windows.txt pyinstaller
if errorlevel 1 exit /b 1
if exist dist-win rmdir /s /q dist-win
if exist build-win rmdir /s /q build-win
pyinstaller --noconfirm --distpath dist-win --workpath build-win packaging\windows\onedrive-klient.spec
if errorlevel 1 exit /b 1
echo.
echo Aplikace: dist-win\onedrive-klient\onedrive-klient.exe
rem --- prenosna verze (zip)
if not exist dist mkdir dist
powershell -NoProfile -Command "Compress-Archive -Path 'dist-win\onedrive-klient' -DestinationPath 'dist\onedrive-klient-%VERSION%-windows-portable.zip' -Force"
if errorlevel 1 exit /b 1
echo Prenosna verze: dist\onedrive-klient-%VERSION%-windows-portable.zip

rem --- instalator (NSIS)
set MAKENSIS=
where makensis >nul 2>nul && set MAKENSIS=makensis
if not defined MAKENSIS if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined MAKENSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles%\NSIS\makensis.exe"
if not defined MAKENSIS (
  echo NSIS ^(makensis^) nenalezen - instalator se nevytvoril. Stahni ho z https://nsis.sourceforge.io/Download
  goto konec
)
%MAKENSIS% /DVERSION=%VERSION% /DROOT="%CD%" packaging\windows\installer.nsi
if errorlevel 1 exit /b 1
echo Instalator: dist\onedrive-klient-%VERSION%-setup.exe

:konec
endlocal
