#define AppName "Fall-JEPA Manager"
#define AppVersion "1.3.0"
#define AppExe "Fall-JEPA-Manager.exe"
#ifndef ReleaseDir
#define ReleaseDir "dist\1.3.0"
#endif

[Setup]
AppId={{3EC868EB-77E2-4583-98D8-01BEE9A15AFA}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Fall-JEPA Project
DefaultDirName={localappdata}\Programs\Fall-JEPA Manager
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#ReleaseDir}
OutputBaseFilename=Fall-JEPA-Manager-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
#ifexist "resources\manager.ico"
SetupIconFile=resources\manager.ico
#endif

[Languages]
#ifdef HasChineseMessages
Name: "zh_cn"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "en"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#ReleaseDir}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
