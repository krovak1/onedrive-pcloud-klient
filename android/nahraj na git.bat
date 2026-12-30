@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%ProgramFiles%\Git\bin\bash.exe" ( "%ProgramFiles%\Git\bin\bash.exe" "nahraj na git.sh" %* ) else ( echo Chybi Git: winget install Git.Git )
pause
