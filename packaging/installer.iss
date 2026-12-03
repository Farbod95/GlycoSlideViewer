; Inno Setup 6 script for GlycoSlide Viewer (per-user install, no administrator rights needed)
; Build: ISCC.exe /DAppVersion=0.2.1 packaging\installer.iss   (after PyInstaller)
#ifndef AppVersion
  #define AppVersion "0.2.1"
#endif
#define AppName "GlycoSlide Viewer"
[Setup]
AppId={{6C1E7C52-3D2B-4B6E-9C2A-6B1F2E0A9D41}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=GlycoSlide
DefaultDirName={localappdata}\Programs\GlycoSlideViewer
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=GlycoSlideViewer-Setup-{#AppVersion}
SetupIconFile=glycoslide.ico
UninstallDisplayIcon={app}\GlycoSlideViewer.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
ChangesAssociations=yes
[Files]
Source: "..\dist\GlycoSlideViewer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\GlycoSlideViewer.exe"
Name: "{group}\{#AppName} self-test"; Filename: "{app}\GlycoSlideViewer.exe"; Parameters: "--self-test"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\GlycoSlideViewer.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "assoc"; Description: "Open GlycoSlide project files (.gsproj) with {#AppName}"
[Registry]
Root: HKCU; Subkey: "Software\Classes\.gsproj"; ValueType: string; ValueName: ""; ValueData: "GlycoSlide.Project"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKCU; Subkey: "Software\Classes\GlycoSlide.Project"; ValueType: string; ValueName: ""; ValueData: "GlycoSlide project"; Flags: uninsdeletekey; Tasks: assoc
Root: HKCU; Subkey: "Software\Classes\GlycoSlide.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\GlycoSlideViewer.exe,0"; Tasks: assoc
Root: HKCU; Subkey: "Software\Classes\GlycoSlide.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\GlycoSlideViewer.exe"" ""%1"""; Tasks: assoc
[Run]
Filename: "{app}\GlycoSlideViewer.exe"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent
