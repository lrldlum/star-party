; Per-user Star Party installer. No admin. No firewall changes: ASIAIR SMB is outbound TCP 445.
Unicode True
RequestExecutionLevel user
ManifestDPIAware true

!define APPNAME "Star Party"
!define SRC "client-unpacked/StarParty-win32-x64"

Name "${APPNAME}"
OutFile "StarPartySetup-Client.exe"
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
; App and installer icons: upgraded frames-and-star artwork.
Icon "starparty_installer.ico"
UninstallIcon "starparty_installer.ico"
!define MUI_ICON "starparty_installer.ico"
!define MUI_UNICON "starparty_installer.ico"

!include "MUI2.nsh"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

VIProductVersion "1.0.0.2"
VIFileVersion "1.0.0.2"
VIAddVersionKey "ProductName" "Star Party"
VIAddVersionKey "FileDescription" "Star Party"
VIAddVersionKey "CompanyName" "Polaroy Technologies LLC"
VIAddVersionKey "LegalCopyright" "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."
VIAddVersionKey "Comments" "https://polaroytech.com  info@polaroytech.com"
VIAddVersionKey "FileVersion" "1.0.0.2"

Section "Install"
  SetOutPath "$INSTDIR"
  File /r "${SRC}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\Star Party"
  CreateShortCut "$DESKTOP\Star Party.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty_app.ico" 0
  CreateShortCut "$SMPROGRAMS\Star Party\Star Party.lnk" "$INSTDIR\StarParty.exe" "" "$INSTDIR\starparty_app.ico" 0
  CreateShortCut "$SMPROGRAMS\Star Party\Uninstall Star Party.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\starparty_app.ico" 0
  WriteRegStr HKCU "Software\Star Party" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Star Party" "AppUserModelID" "com.polaroytech.starparty"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "DisplayName" "Star Party"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "DisplayIcon" "$INSTDIR\starparty_app.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "Publisher" "Polaroy Technologies LLC"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "URLInfoAbout" "https://polaroytech.com"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "HelpLink" "https://polaroytech.com"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "Contact" "info@polaroytech.com"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "URLUpdateInfo" "https://polaroytech.com"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\Star Party.lnk"
  Delete "$SMPROGRAMS\Star Party\Star Party.lnk"
  Delete "$SMPROGRAMS\Star Party\Uninstall Star Party.lnk"
  RMDir "$SMPROGRAMS\Star Party"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Star Party"
  DeleteRegKey HKCU "Software\Star Party"
  RMDir /r "$INSTDIR"
SectionEnd
