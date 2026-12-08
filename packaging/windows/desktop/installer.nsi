; Per-user Star Party installer. No admin. NSIS RequestExecutionLevel user.
Unicode True
RequestExecutionLevel user
ManifestDPIAware true

!define APPNAME "Star Party"
!define SRC "win-unpacked"

Name "${APPNAME}"
OutFile "StarPartySetup.exe"
InstallDir "$LOCALAPPDATA\StarParty"
InstallDirRegKey HKCU "Software\Star Party" "InstallDir"

SetCompressor /SOLID lzma

Function .onInit
  SetShellVarContext current
FunctionEnd

Function un.onInit
  SetShellVarContext current
FunctionEnd
BrandingText "Star Party"
Icon "starparty.ico"
UninstallIcon "starparty.ico"

!include "MUI2.nsh"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

VIProductVersion "1.0.0.8"
VIFileVersion "1.0.0.8"
VIAddVersionKey "ProductName" "Star Party"
VIAddVersionKey "FileDescription" "Star Party"
VIAddVersionKey "CompanyName" "Star Party"
VIAddVersionKey "LegalCopyright" "Star Party"
VIAddVersionKey "FileVersion" "1.0.0.8"

Section "Install"
  ; Upgrade in place for this user. Frames stay under %LOCALAPPDATA%\StarPartyHost.
  SetOverwrite on
  SetOutPath "$INSTDIR"
  ; Drop the old bundled web app so stale chunks from earlier builds do not stay behind.
  RMDir /r "$INSTDIR\resources\app\overlay\app\backend\app\static\webapp"
  File /r "${SRC}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  Delete "$DESKTOP\Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Host (GPU).lnk"
  Delete "$DESKTOP\Star Party Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party Host (GPU).lnk"
  CreateDirectory "$SMPROGRAMS\Star Party"
  CreateShortCut "$DESKTOP\Star Party.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty.ico" 0
  CreateShortCut "$SMPROGRAMS\Star Party\Star Party.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty.ico" 0
  ; Also a top-level Start Menu entry, so "Star Party" shows in the Start menu app list without opening the folder.
  CreateShortCut "$SMPROGRAMS\Star Party.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty.ico" 0
  CreateShortCut "$SMPROGRAMS\Star Party\Uninstall Star Party.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\starparty.ico" 0
  ; Refresh the icon cache so the new icon shows now (no reboot).
  nsExec::Exec '"$SYSDIR\ie4uinit.exe" -show'
  WriteRegStr HKCU "Software\Star Party" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "DisplayName" "Star Party"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "DisplayIcon" "$INSTDIR\starparty.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "DisplayVersion" "1.0.0.8"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "Publisher" "Star Party"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Host (GPU).lnk"
  Delete "$DESKTOP\Star Party Host (GPU).lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party Host (GPU).lnk"
  Delete "$DESKTOP\Star Party.lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party.lnk"
  Delete "$SMPROGRAMS\Star Party\Uninstall Star Party.lnk"
  Delete "$SMPROGRAMS\Star Party.lnk"
  RMDir "$SMPROGRAMS\Star Party"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party"
  DeleteRegKey HKCU "Software\Star Party"
  RMDir /r "$INSTDIR"
SectionEnd
