; NSIS instalátor pro OneDrive Klient / pCloud Klient (Windows).
; Sestavení:  makensis /DBRAND=onedrive|pcloud /DVERSION=4.0.0 /DROOT="C:\cesta\k\projektu" packaging\windows\installer.nsi
; Vstup:      dist-win\<cmd>\   (výstup PyInstalleru)
; Výstup:     dist\<cmd>-<verze>-setup.exe
Unicode true

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!ifndef BRAND
  !define BRAND "onedrive"
!endif
!if "${BRAND}" == "pcloud"
  !define APPNAME "pCloud Klient"
  !define PROG "pcloud-klient"
  !define KEYNAME "PCloudKlient"
  !define CONFDIR "pcloud-klient"
!else
  !define APPNAME "OneDrive Klient"
  !define PROG "onedrive-klient"
  !define KEYNAME "OneDriveKlient"
  !define CONFDIR "onedrive-native"
!endif
!define EXE "${PROG}.exe"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${KEYNAME}"
!define RUNKEY "Software\Microsoft\Windows\CurrentVersion\Run"
; kořen projektu: build-windows.bat ho předá jako /DROOT="%CD%" (absolutní cesta); jinak se odvodí od skriptu
!ifndef ROOT
  !define ROOT "${__FILEDIR__}/../.."
!endif
!define SRCDIR "${ROOT}/dist-win/${PROG}"
!define ICON "${ROOT}/assets/${PROG}.ico"
!define LICENSEFILE "${ROOT}/LICENSE"

Name "${APPNAME}"
OutFile "${ROOT}/dist/${PROG}-${VERSION}-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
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

LangString SEC_MAIN ${LANG_CZECH} "${APPNAME} (povinné)"
LangString SEC_MAIN ${LANG_ENGLISH} "${APPNAME} (required)"
LangString SEC_DESKTOP ${LANG_CZECH} "Zástupce na ploše"
LangString SEC_DESKTOP ${LANG_ENGLISH} "Desktop shortcut"
LangString UNINST_DATA ${LANG_CZECH} "Smazat také nastavení, přihlášení a historii (%APPDATA%\${CONFDIR})?"
LangString UNINST_DATA ${LANG_ENGLISH} "Also delete settings, sign-in and history (%APPDATA%\${CONFDIR})?"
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
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${PROG}.ico"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\$(UNINST_LINK).lnk" "$INSTDIR\uninstall.exe"

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "Marek Chromý"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\${PROG}.ico"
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
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${PROG}.ico"
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /F /IM ${EXE}'
  Sleep 600
  DeleteRegValue HKCU "${RUNKEY}" "${KEYNAME}"
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
  IfSilent done
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(UNINST_DATA)" IDNO done
  RMDir /r "$APPDATA\${CONFDIR}"
done:
SectionEnd
