#ifndef MyAppVersion
  #define MyAppVersion "1.4.2"
#endif
#define MyAppName "MT5 Auto Trader"
#define MyAppPublisher "MT5 Auto Trader"
#define MyAppExeName "MT5AutoTrader.exe"

[Setup]
AppId={{B8B7A61E-4E68-4C55-94A7-72B7A86A1F31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\MT5AutoTrader
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=MT5AutoTrader-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes
CloseApplicationsFilter=MT5AutoTrader.exe
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=assets\mt5auto.ico
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "dist\MT5AutoTrader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\MT5 Auto Trader"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\MT5 Auto Trader"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch MT5 Auto Trader"; Flags: nowait postinstall skipifsilent
