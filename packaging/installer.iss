#define AppName "RouterForge"
#ifndef AppVersion
  #define AppVersion "2.0.3b2"
#endif

[Setup]
AppId={{8E4F8B92-7A31-4B5A-9D31-2A67B3F9C041}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=theaceem
DefaultDirName={localappdata}\Programs\RouterForge
DefaultGroupName=RouterForge
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=RouterForge-Setup
SetupIconFile=..\src\routerforge\data\routerforge.ico
UninstallDisplayIcon={app}\RouterForge.exe
ArchitecturesInstallIn64BitMode=x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\RouterForge.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\routerforge-cli.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\RouterForge"; Filename: "{app}\RouterForge.exe"; IconFilename: "{app}\RouterForge.exe"; IconIndex: 0; AppUserModelID: "theaceem.RouterForge"
Name: "{group}\RouterForge CLI"; Filename: "{app}\routerforge-cli.exe"
Name: "{autodesktop}\RouterForge"; Filename: "{app}\RouterForge.exe"; Tasks: desktopicon; IconFilename: "{app}\RouterForge.exe"; IconIndex: 0; AppUserModelID: "theaceem.RouterForge"

[Run]
Filename: "{app}\RouterForge.exe"; Description: "Launch RouterForge"; Flags: postinstall nowait skipifsilent
