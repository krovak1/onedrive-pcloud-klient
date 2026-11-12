; NSIS instalátor pro OneDrive Klient (Windows).
; Sestavení:  makensis /DVERSION=3.2.0 /DROOT="C:\cesta\k\projektu" packaging\windows\installer.nsi
; Vstup:      dist-win\onedrive-klient\   (výstup PyInstalleru)
; Výstup:     dist\onedrive-klient-<verze>-setup.exe
Unicode true

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define APPNAME "OneDrive Klient"
!define EXE "onedrive-klient.exe"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\OneDriveKlient"
!define RUNKEY "Software\Microsoft\Windows\CurrentVersion\Run"
; kořen projektu: build-windows.bat ho předá jako /DROOT="%CD%" (absolutní cesta); jinak se odvodí od skriptu
!ifndef ROOT
  !define ROOT "${__FILEDIR__}/../.."
!endif
!define SRCDIR "${ROOT}/dist-win/onedrive-klient"
!define ICON "${ROOT}/assets/onedrive-klient.ico"
!define LICENSEFILE "${ROOT}/LICENSE"

Name "${APPNAME}"
OutFile "${ROOT}/dist/onedrive-klient-${VERSION}-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\OneDrive Klient"
InstallDirRegKey HKCU "${UNINSTKEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APPNAME} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} - instalator"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "MIT License"

!include "MUI2.nsh"
!include "FileFunc.nsh"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${LICENSEFILE}"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Czech"
!insertmacro MUI_LANGUAGE "English"

LangString SEC_MAIN ${LANG_CZECH} "OneDrive Klient (povinné)"
LangString SEC_MAIN ${LANG_ENGLISH} "OneDrive Klient (required)"
LangString SEC_DESKTOP ${LANG_CZECH} "Zástupce na ploše"
LangString SEC_DESKTOP ${LANG_ENGLISH} "Desktop shortcut"
LangString UNINST_DATA ${LANG_CZECH} "Smazat také nastavení, přihlášení a historii (%APPDATA%\onedrive-native)?"
LangString UNINST_DATA ${LANG_ENGLISH} "Also delete settings, sign-in and history (%APPDATA%\onedrive-native)?"
LangString UNINST_LINK ${LANG_CZECH} "Odinstalovat"
LangString UNINST_LINK ${LANG_ENGLISH} "Uninstall"

Section "$(SEC_MAIN)" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  ; při aktualizaci ukončit běžící aplikaci a vyčistit starou verzi
  nsExec::Exec 'taskkill /F /IM ${EXE}'
  Sleep 600
  RMDir /r "$INSTDIR\_internal"
  File /r "${SRCDIR}/*.*"
  File "${ICON}"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\onedrive-klient.ico"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\$(UNINST_LINK).lnk" "$INSTDIR\uninstall.exe"

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "Marek Chromý"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\onedrive-klient.ico"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTKEY}" "EstimatedSize" "$0"
SectionEnd

Section /o "$(SEC_DESKTOP)" SecDesktop
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\onedrive-klient.ico"
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /F /IM ${EXE}'
  Sleep 600
  DeleteRegValue HKCU "${RUNKEY}" "OneDriveKlient"
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
  IfSilent done
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(UNINST_DATA)" IDNO done
  RMDir /r "$APPDATA\onedrive-native"
done:
SectionEnd
