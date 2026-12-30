@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
rem Sestaví APK NewsForge ve Windows.   scripts\build-apk.bat [release]
cd /d "%~dp0.."
set "TYPE=%~1"
if "%TYPE%"=="" set "TYPE=debug"

rem --- Java 17+ (doporučeno JDK 21: winget install EclipseAdoptium.Temurin.21.JDK)
where java >nul 2>nul
if errorlevel 1 (
    echo Java nenalezena - instaluji Temurin JDK 21 pres winget...
    winget install -e --id EclipseAdoptium.Temurin.21.JDK --accept-package-agreements --accept-source-agreements
    echo Otevrete nove okno prikazove radky a spustte skript znovu.
    pause & exit /b 1
)

rem --- Android SDK
if not defined ANDROID_HOME set "ANDROID_HOME=%LOCALAPPDATA%\Android\Sdk"
if not exist "%ANDROID_HOME%\platforms\android-35" (
    echo Stahuji Android SDK do %ANDROID_HOME% ...
    mkdir "%ANDROID_HOME%\cmdline-tools" 2>nul
    powershell -NoProfile -Command "Invoke-WebRequest https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip -OutFile $env:TEMP\newsforge-tools.zip; Expand-Archive -Force $env:TEMP\newsforge-tools.zip $env:TEMP\newsforge-tools"
    rmdir /s /q "%ANDROID_HOME%\cmdline-tools\latest" 2>nul
    move "%TEMP%\newsforge-tools\cmdline-tools" "%ANDROID_HOME%\cmdline-tools\latest" >nul
    set "SM=%ANDROID_HOME%\cmdline-tools\latest\bin\sdkmanager.bat"
    for /l %%i in (1,1,8) do echo y>>"%TEMP%\newsforge-yes.txt"
    call "!SM!" --sdk_root="%ANDROID_HOME%" --licenses < "%TEMP%\newsforge-yes.txt"
    call "!SM!" --sdk_root="%ANDROID_HOME%" "platform-tools" "platforms;android-35" "build-tools;35.0.0"
)
set "SDKDIR=%ANDROID_HOME:\=\\%"
> local.properties echo sdk.dir=%SDKDIR%

for /f "tokens=2 delims==" %%v in ('findstr /c:"versionName" app\build.gradle.kts') do set "VER=%%~v"
set "VER=%VER: =%"
set VER=%VER:"=%

if not exist dist mkdir dist
if /i "%TYPE%"=="release" (
    call gradlew.bat --no-daemon assembleRelease || (pause & exit /b 1)
    copy /y app\build\outputs\apk\release\app-release.apk "dist\NewsForge-%VER%.apk" >nul
    echo Hotovo: dist\NewsForge-%VER%.apk
) else (
    call gradlew.bat --no-daemon assembleDebug || (pause & exit /b 1)
    copy /y app\build\outputs\apk\debug\app-debug.apk "dist\NewsForge-%VER%-debug.apk" >nul
    echo Hotovo: dist\NewsForge-%VER%-debug.apk
)
echo Instalace pres USB ladeni: adb install -r dist\NewsForge-%VER%-debug.apk
pause
