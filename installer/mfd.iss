; Inno Setup script - builds MFDManager-Setup-vX.Y.Z.exe (run by the GitHub release workflow:  iscc /DAppVersion=1.1.0 installer\mfd.iss)
; Installs for the current Windows user (no administrator rights needed). Data lives in %LOCALAPPDATA%\MFDManager and is never touched.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1A8D2E-5B7F-4E43-9B0A-3F0D7A5C21E9}
AppName=MFD Manager
AppVersion={#AppVersion}
AppVerName=MFD Manager {#AppVersion}
AppPublisher=MFD Manager
DefaultDirName={autopf}\MFD Manager
DefaultGroupName=MFD Manager
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=MFDManager-Setup-v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=MFD Manager
UninstallDisplayIcon={app}\MFDManager.exe
CloseApplications=yes
CloseApplicationsFilter=MFDManager.exe
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start MFD Manager automatically when I sign in to Windows"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist-pyi\MFDManager\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\MFD Manager"; Filename: "{app}\MFDManager.exe"
Name: "{autodesktop}\MFD Manager"; Filename: "{app}\MFDManager.exe"; Tasks: desktopicon
Name: "{userstartup}\MFD Manager"; Filename: "{app}\MFDManager.exe"; Tasks: startup

[Run]
; normal install: offer to start it. Silent update (started from inside the app): start it again automatically.
Filename: "{app}\MFDManager.exe"; Description: "Start MFD Manager now"; Flags: nowait postinstall skipifsilent
Filename: "{app}\MFDManager.exe"; Flags: nowait; Check: WizardSilent

; Nothing under [UninstallDelete] on purpose: uninstalling removes the program but keeps your data folder.
