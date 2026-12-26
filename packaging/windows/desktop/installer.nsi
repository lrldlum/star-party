; Per-user Star Party installer. No admin. NSIS RequestExecutionLevel user.
Unicode True
RequestExecutionLevel user
ManifestDPIAware true

; A test install is compiled with /DSTARPARTY_TEST=1. It gets its own name, AppId,
; shortcuts, HKCU software key and uninstall key, and it does not touch the real ones.
!ifndef STARPARTY_TEST
  !define STARPARTY_TEST 0
!endif

!define SRC "win-unpacked"
!if ${STARPARTY_TEST} == 1
  !define APPNAME "Star Party Test"
  !define LINKNAME "Star Party Test"
  !define REGKEY "Software\Star Party Test"
  !define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party Test"
  !define APPID "com.polaroytech.starparty.test"
  !define INSTALLROOT "$LOCALAPPDATA\StarPartyTest"
  !define OUTNAME "StarPartySetup-Test.exe"
!else
  !define APPNAME "Star Party"
  !define LINKNAME "Star Party"
  !define REGKEY "Software\Star Party"
  !define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party"
  !define APPID "com.polaroytech.starparty"
  !define INSTALLROOT "$LOCALAPPDATA\StarParty"
  !define OUTNAME "StarPartySetup.exe"
!endif
!define APPVERSION "1.0.3.4"

Name "${APPNAME}"
OutFile "${OUTNAME}"
InstallDir "${INSTALLROOT}"
InstallDirRegKey HKCU "${REGKEY}" "InstallDir"

SetCompressor /SOLID lzma

!macro GuardTestDirectory
  !if ${STARPARTY_TEST} == 1
    ; Fresh installs have no directory to resolve. Strip only trailing separators.
    StrCpy $0 "$INSTDIR"
  trim_separator:
    StrCpy $1 $0 1 -1
    StrCmp $1 "\" strip_separator
    StrCmp $1 "/" strip_separator check_suffix
  strip_separator:
    StrCpy $0 $0 -1
    Goto trim_separator
  check_suffix:
    ; StrCmp is case-insensitive. Include the separator to require a whole component.
    StrCpy $1 $0 "" -14
    StrCmp $1 "\StarPartyTest" +2
    Abort "Test installation directory must end in \StarPartyTest"
    StrCpy $INSTDIR $0
  !endif
!macroend

Function .onInit
  SetShellVarContext current
  !insertmacro GuardTestDirectory
FunctionEnd

Function un.onInit
  SetShellVarContext current
  !insertmacro GuardTestDirectory
FunctionEnd
BrandingText "Star Party"
; App and installer icons: upgraded frames-and-star artwork.
Icon "starparty_installer.ico"
UninstallIcon "starparty_installer.ico"
!define MUI_ICON "starparty_installer.ico"
!define MUI_UNICON "starparty_installer.ico"

!include "MUI2.nsh"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

VIProductVersion "${APPVERSION}"
VIFileVersion "${APPVERSION}"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME}"
VIAddVersionKey "CompanyName" "Polaroy Technologies LLC"
VIAddVersionKey "LegalCopyright" "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."
VIAddVersionKey "Comments" "https://polaroytech.com  info@polaroytech.com"
VIAddVersionKey "FileVersion" "${APPVERSION}"

Section "Install"
  ; Upgrade in place for this user. Frames stay under %LOCALAPPDATA%\StarPartyHost.
  SetOverwrite on
  SetOutPath "$INSTDIR"
  File /r "${SRC}\*.*"
  !if ${STARPARTY_TEST} == 1
    FileOpen $0 "$INSTDIR\starparty.test" w
    IfErrors 0 +2
    Abort "Cannot mark the test installation"
    FileClose $0
  !else
    Delete "$INSTDIR\starparty.test"
  !endif
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  !if ${STARPARTY_TEST} != 1
  Delete "$DESKTOP\Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Host (GPU).lnk"
  Delete "$DESKTOP\Star Party Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party Host (GPU).lnk"
  !endif
  CreateDirectory "$SMPROGRAMS\${LINKNAME}"
  CreateShortCut "$DESKTOP\${LINKNAME}.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty_app.ico" 0
  CreateShortCut "$SMPROGRAMS\${LINKNAME}\${LINKNAME}.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty_app.ico" 0
  CreateShortCut "$SMPROGRAMS\${LINKNAME}\Uninstall ${LINKNAME}.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\starparty_app.ico" 0
  WriteRegStr HKCU "${REGKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${REGKEY}" "AppUserModelID" "${APPID}"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${APPVERSION}"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\starparty_app.ico"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "Polaroy Technologies LLC"
  WriteRegStr HKCU "${UNKEY}" "URLInfoAbout" "https://polaroytech.com"
  WriteRegStr HKCU "${UNKEY}" "HelpLink" "https://polaroytech.com"
  WriteRegStr HKCU "${UNKEY}" "Contact" "info@polaroytech.com"
  WriteRegStr HKCU "${UNKEY}" "URLUpdateInfo" "https://polaroytech.com"
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  !if ${STARPARTY_TEST} != 1
  Delete "$DESKTOP\Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Host (GPU).lnk"
  Delete "$DESKTOP\Star Party Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party Host (GPU).lnk"
  !endif
  Delete "$DESKTOP\${LINKNAME}.lnk"
  Delete "$SMPROGRAMS\${LINKNAME}\${LINKNAME}.lnk"
  Delete "$SMPROGRAMS\${LINKNAME}\Uninstall ${LINKNAME}.lnk"
  RMDir "$SMPROGRAMS\${LINKNAME}"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "${REGKEY}"
  !if ${STARPARTY_TEST} == 1
    ; /S keeps StarPartyTestData. /DELETEDATA removes it. A prompt defaults to keep.
    StrCpy $0 $CMDLINE
    StrCpy $1 0
    test_data_scan:
      StrCmp $0 "" test_data_prompt
      StrCpy $2 $0 11
      StrCmp $2 "/DELETEDATA" test_data_delete
      StrCpy $0 $0 "" 1
      Goto test_data_scan
    test_data_prompt:
      IfSilent test_data_keep
      MessageBox MB_YESNO|MB_DEFBUTTON2 "Delete Star Party Test data (about 3 GB) in $LOCALAPPDATA\StarPartyTestData?$\n$\nNo keeps it." IDYES test_data_delete IDNO test_data_keep
    test_data_delete:
      RMDir /r "$LOCALAPPDATA\StarPartyTestData"
      RMDir /r "$APPDATA\Star Party Test"
    test_data_keep:
  !endif
  RMDir /r "$INSTDIR"
  ; NSIS runs from %TEMP%\~nsu*.tmp. Retry until that copy unlocks, then delete
  ; the file or the ~nsu folder. Never remove %TEMP% itself. The window stays hidden.
  StrCpy $R9 "$TEMP\sp-uninst-cleanup.cmd"
  FileOpen $R8 $R9 w
  FileWrite $R8 "@echo off$\r$\n"
  FileWrite $R8 "set /a N=0$\r$\n"
  FileWrite $R8 ":again$\r$\n"
  FileWrite $R8 "set /a N+=1$\r$\n"
  FileWrite $R8 "if %N% GTR 40 goto done$\r$\n"
  FileWrite $R8 "ping -n 2 127.0.0.1 >nul$\r$\n"
  FileWrite $R8 'del /f /q "$EXEPATH" >nul 2>&1$\r$\n'
  FileWrite $R8 'if exist "$EXEPATH" goto again$\r$\n'
  FileWrite $R8 'if /I "$EXEDIR"=="$TEMP" goto done$\r$\n'
  FileWrite $R8 'echo "$EXEDIR"| find /I "~nsu" >nul || goto done$\r$\n'
  FileWrite $R8 'rmdir /s /q "$EXEDIR" >nul 2>&1$\r$\n'
  FileWrite $R8 ":done$\r$\n"
  FileWrite $R8 'del /f /q "%~f0" >nul 2>&1$\r$\n'
  FileWrite $R8 "exit$\r$\n"
  FileClose $R8
  ExecShell "" "$SYSDIR\cmd.exe" '/c "$TEMP\sp-uninst-cleanup.cmd"' SW_HIDE
SectionEnd
