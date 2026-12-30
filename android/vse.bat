@echo off
chcp 65001 >nul
rem Udela vsechno vcetne vydani, viz vse.sh. Potreba: Git, GitHub CLI a Java (winget install Git.Git GitHub.cli EclipseAdoptium.Temurin.21.JDK)
cd /d "%~dp0"
if exist "%ProgramFiles%\Git\bin\bash.exe" ( "%ProgramFiles%\Git\bin\bash.exe" vse.sh %* ) else ( echo Chybi Git: winget install Git.Git )
pause
