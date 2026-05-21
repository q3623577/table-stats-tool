#define MyAppName "表格统计工具"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "OpenAI Codex"
#define MyAppExeName "TableStatsTool.exe"

[Setup]
AppId={{58FEF5C6-C0DD-4D55-A2CB-0F9E12D7F4CA}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\TableStatsTool
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=TableStatsTool-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=lowest

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\TableStatsTool\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\windows\seed_data\*"; DestDir: "{localappdata}\TableStatsTool\data"; Flags: ignoreversion recursesubdirs createallsubdirs onlyifdoesntexist

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autoprograms}\{#MyAppName}\打开数据目录"; Filename: "{cmd}"; Parameters: "/c start """" ""%LOCALAPPDATA%\TableStatsTool\data"""; Tasks: opendatadir
Name: "{autoprograms}\{#MyAppName}\打开日志目录"; Filename: "{cmd}"; Parameters: "/c start """" ""%LOCALAPPDATA%\TableStatsTool\logs"""; Tasks: openlogdir

[Tasks]
Name: "opendatadir"; Description: "创建“打开数据目录”快捷方式"; GroupDescription: "附加选项:"
Name: "openlogdir"; Description: "创建“打开日志目录”快捷方式"; GroupDescription: "附加选项:"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动表格统计工具"; Flags: nowait postinstall skipifsilent
