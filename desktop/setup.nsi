Unicode True
Name "Aerovhyn"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Aerovhyn Desktop"
RequestExecutionLevel user
SetCompressor zlib
Page directory
Page instfiles
Section
 IfFileExists "$INSTDIR\runtime\*.*" 0 +3
 IfFileExists "$INSTDIR\runtime\resources\station\desktop\main.py" +2 0
 Abort "Choose an empty installation directory."
 SetOutPath "$INSTDIR\runtime"
 File /r "${SOURCE}\*"
 CreateShortcut "$DESKTOP\Aerovhyn.lnk" "$INSTDIR\runtime\Aerovhyn.exe"
 CreateShortcut "$SMPROGRAMS\Aerovhyn.lnk" "$INSTDIR\runtime\Aerovhyn.exe"
 WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd
Section "Uninstall"
 Delete "$DESKTOP\Aerovhyn.lnk"
 Delete "$SMPROGRAMS\Aerovhyn.lnk"
 RMDir /r "$INSTDIR\runtime"
 Delete "$INSTDIR\Uninstall.exe"
 RMDir "$INSTDIR"
SectionEnd
