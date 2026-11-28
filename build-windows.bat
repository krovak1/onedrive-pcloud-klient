@echo off
rem Sestaví OneDrive Klient a pCloud Klient pro Windows: aplikace (PyInstaller), přenosné zipy a instalátory (NSIS, pokud je nainstalován).
rem Použití: build-windows.bat [onedrive|pcloud]   (bez parametru se sestaví obě aplikace)
setlocal
cd /d "%~dp0"
set /p VERSION=<VERSION
where python >nul 2>nul
if errorlevel 1 (
  echo Python nenalezen - zkousim ho nainstalovat pres winget...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo winget neni k dispozici. Nainstaluj Python 3.12 z python.org ^(zaskrtni "Add python.exe to PATH"^) a spust skript znovu.
    if not defined CI pause
    exit /b 1
  )
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo Python byl nainstalovan. Zavri toto okno a spust build-windows.bat znovu ^(aby se nacetla nova cesta PATH^).
  if not defined CI pause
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
if not exist dist mkdir dist

set MAKENSIS=
where makensis >nul 2>nul && set MAKENSIS=makensis
if not defined MAKENSIS if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined MAKENSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles%\NSIS\makensis.exe"
if not defined MAKENSIS (
  where winget >nul 2>nul
  if not errorlevel 1 (
    echo NSIS nenalezen - instaluji pres winget...
    winget install -e --id NSIS.NSIS --accept-package-agreements --accept-source-agreements
    if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles(x86)%\NSIS\makensis.exe"
    if not defined MAKENSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set MAKENSIS="%ProgramFiles%\NSIS\makensis.exe"
  )
)

set F_ONEDRIVE=
set F_PCLOUD=
if "%~1"=="" (
  call :build onedrive onedrive-klient
  if errorlevel 1 set F_ONEDRIVE=1
  call :build pcloud pcloud-klient
  if errorlevel 1 set F_PCLOUD=1
) else if "%~1"=="pcloud" (
  call :build pcloud pcloud-klient
  if errorlevel 1 set F_PCLOUD=1
) else (
  call :build onedrive onedrive-klient
  if errorlevel 1 set F_ONEDRIVE=1
)
echo.
echo ===== Vysledek =====
if exist dist\*.exe dir /b dist\*.exe
if exist dist\*.zip dir /b dist\*.zip
if defined F_ONEDRIVE echo CHYBA: OneDrive Klient se nepodarilo sestavit - viz hlaseni vyse.
if defined F_PCLOUD echo CHYBA: pCloud Klient se nepodarilo sestavit - viz hlaseni vyse.
if defined F_ONEDRIVE goto failed
if defined F_PCLOUD goto failed
echo Hotovo, vysledky jsou ve slozce dist\
if not defined CI pause
endlocal
exit /b 0

:failed
if not defined CI pause
endlocal
exit /b 1

:build
rem %1 = onedrive|pcloud, %2 = nazev programu
echo === %2 %VERSION% - sestaveni pro Windows ===
set ODBRAND=%1
pyinstaller --noconfirm --distpath dist-win --workpath build-win\%1 packaging\windows\app.spec
if errorlevel 1 exit /b 1
if not exist dist-win\%2\%2.exe (
  echo CHYBA: PyInstaller nevytvoril dist-win\%2\%2.exe
  exit /b 1
)
echo Aplikace: dist-win\%2\%2.exe
powershell -NoProfile -Command "Compress-Archive -Path 'dist-win\%2' -DestinationPath 'dist\%2-%VERSION%-windows-portable.zip' -Force"
if errorlevel 1 exit /b 1
echo Prenosna verze: dist\%2-%VERSION%-windows-portable.zip
if not defined MAKENSIS (
  echo NSIS ^(makensis^) nenalezen - instalator se nevytvoril. Stahni ho z https://nsis.sourceforge.io/Download
  exit /b 0
)
%MAKENSIS% /DBRAND=%1 /DVERSION=%VERSION% /DROOT="%CD%" packaging\windows\installer.nsi
if errorlevel 1 exit /b 1
echo Instalator: dist\%2-%VERSION%-setup.exe
exit /b 0
