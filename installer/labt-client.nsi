; labt-client.nsi - the Windows installer of labt-client (from phnt's phnt-client.nsi), for a facility user's own
; computer, for every instrument:
;   makensis /DVERSION=<version> /DEXE=<labt-client-windows-x64.exe> /DOUTFILE=<labt-client-setup.exe> labt-client.nsi
; It installs one file, labt-client.exe (the client built with Node into one executable: no Node.js needed), for this
; Windows account only (no administrator rights), and adds to every chat app it finds (ChatGPT desktop / Codex, Gemini
; CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, LM Studio Bionic) one entry per instrument ticked: the
; Raman (ls6t), the SEM (phnt), the digital microscope (dsxt), or one entry for any instrument (one at a time). Run
; again to add another instrument. The uninstaller removes every entry. Claude desktop: labt-client-<tool>.mcpb.
; Not an instrument PC's installer: this one never touches an instrument.

Unicode true
SetCompressor /SOLID lzma
ManifestDPIAware true

!ifndef VERSION
  !error "VERSION is not defined"
!endif
!ifndef EXE
  !error "EXE is not defined: the built labt-client-windows-x64.exe"
!endif
!ifndef OUTFILE
  !define OUTFILE "labt-client-setup.exe"
!endif

!define APPNAME "labt-client"
!define PUBLISHER "Nicola Ferralis"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\labt-client"
!define EXENAME "labt-client.exe"

Name "${APPNAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\labt-client"
InstallDirRegKey HKCU "Software\labt-client" "InstallDir"
RequestExecutionLevel user
BrandingText "${APPNAME} ${VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSION}"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${APPNAME} installer"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "MIT license"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "Sections.nsh"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APPNAME} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "This connects your chat apps to the facility's shared instruments: you then use an instrument from your own chat, after starting a session at its PC.$\r$\n$\r$\nIt installs one program for your Windows account (no administrator rights, nothing else needed) and adds an entry to the chat apps it finds: ChatGPT desktop / Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, LM Studio Bionic. For the Claude desktop app, install labt-client-<instrument>.mcpb instead.$\r$\n$\r$\nQuit those chat apps now: they read their settings when they start."
!define MUI_COMPONENTSPAGE_TEXT_TOP "Tick the instruments you use: each gets an entry of its own in your chat apps, so their tools never mix. 'Any instrument' is one entry that pairs with whichever session you start (one at a time). Run this installer again to add another."
!define MUI_FINISHPAGE_TITLE "labt-client is installed"
!define MUI_FINISHPAGE_TEXT "Open your chat app again and start a new chat: the instrument's tools are listed.$\r$\n$\r$\nThen, at the instrument's PC, start its session (Start > <tool> > <tool> session) and type the line its window shows in the chat, or scan its QR code.$\r$\n$\r$\nTo add labt-client to an app installed later, or another instrument: run this installer again."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro AddEntry NAME
  DetailPrint "Adding the entry ${NAME} to your chat apps:"
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" install --no-copy --name ${NAME}'
  Pop $0
  ${If} $0 != 0
    DetailPrint "Some apps were not changed (above, with the reason); the others are done."
  ${EndIf}
!macroend

Section "-program" SecProgram
  ; a chat app may be running the client: it cannot be replaced while it runs (the app starts it again when reopened)
  nsExec::Exec 'taskkill /F /IM ${EXENAME}'
  Pop $0
  Sleep 500
  SetOutPath "$INSTDIR"
  File "/oname=${EXENAME}" "${EXE}"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\labt-client" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
SectionEnd

Section /o "Raman (HORIBA XploRA Plus, ls6t)" SecRaman
  !insertmacro AddEntry "ls6t"
SectionEnd

Section /o "SEM (Thermo Phenom XL, phnt)" SecSEM
  !insertmacro AddEntry "phnt"
SectionEnd

Section /o "Digital microscope (Olympus DSX1000, dsxt)" SecDSX
  !insertmacro AddEntry "dsxt"
SectionEnd

Section "Any instrument, one at a time (labt)" SecAny
  DetailPrint "Adding the entry labt to your chat apps:"
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" install --no-copy'
  Pop $0
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecRaman} "An entry 'ls6t' for the Raman: pairs only with the Raman PC's session."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecSEM} "An entry 'phnt' for the SEM: pairs only with the Phenom PC's session."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDSX} "An entry 'dsxt' for the DSX: pairs only with the DSX PC's session."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAny} "One entry 'labt' for whichever instrument's session you start (one at a time). Ticked unless you tick an instrument."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function .onSelChange
  ; 'Any instrument' is the default only while no instrument is ticked
  ${If} ${SectionIsSelected} ${SecRaman}
  ${OrIf} ${SectionIsSelected} ${SecSEM}
  ${OrIf} ${SectionIsSelected} ${SecDSX}
    ${If} $R9 != "touched"
      !insertmacro UnselectSection ${SecAny}
      StrCpy $R9 "touched"
    ${EndIf}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  ; every entry this client may have added (an entry not there changes nothing)
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" uninstall'
  Pop $0
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" uninstall --name ls6t'
  Pop $0
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" uninstall --name phnt'
  Pop $0
  nsExec::ExecToLog '"$INSTDIR\${EXENAME}" uninstall --name dsxt'
  Pop $0
  nsExec::Exec 'taskkill /F /IM ${EXENAME}'
  Pop $0
  Sleep 500
  Delete "$INSTDIR\${EXENAME}"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
  DeleteRegKey HKCU "Software\labt-client"
  ; ~\.labt-client (each entry's token and the PCs' fingerprints) is kept: it is the user's
SectionEnd
