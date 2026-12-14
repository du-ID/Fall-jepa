#define AppName "守衡 · EquiGuard"
#define AppVersion "1.5.0"
#define AppExe "EquiGuard.exe"
#ifndef ReleaseDir
#define ReleaseDir "dist\1.5.0"
#endif

[Setup]
AppId={{3EC868EB-77E2-4583-98D8-01BEE9A15AFA}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Fall-JEPA Project
DefaultDirName={localappdata}\Programs\EquiGuard
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#ReleaseDir}
OutputBaseFilename=EquiGuard-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
#ifexist "resources\equiguard.ico"
SetupIconFile=resources\equiguard.ico
#endif

[Languages]
#ifdef HasChineseMessages
Name: "zh_cn"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "en"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#ReleaseDir}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
Type: files; Name: "{app}\Fall-JEPA-Manager.exe"
Type: files; Name: "{group}\Fall-JEPA Manager.lnk"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
