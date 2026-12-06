; ChineseSimplified.isl is the upstream translation from
; jrsoftware/issrc, tag is-6_7_3, Files/Languages/Unofficial.
#ifndef AppVersion
  #error AppVersion must be supplied by build-desktop.ps1
#endif
#define AppName "砚台 · AI 作文评阅"
#define Payload "..\.build\desktop-release\Yantai"

[Setup]
AppId=Yantai.EssayStudio
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
UninstallDisplayIcon={app}\Yantai.exe
DefaultDirName={code:DefaultInstallDir}
DefaultGroupName={#AppName}
DisableDirPage=no
DisableProgramGroupPage=yes
AllowNoIcons=yes
AppendDefaultDirName=no
DirExistsWarning=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
OutputDir=..\release
OutputBaseFilename=Yantai-{#AppVersion}-Windows-x64-Setup
SetupIconFile=..\assets\yantai.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Messages]
SelectDirBrowseLabel=从便携版升级时，请选择旧 Yantai.exe 所在的文件夹，以便沿用已有作文和设置。

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#Payload}\Yantai.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\Yantai.exe.config"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\Yantai.exe"; WorkingDir: "{app}"; AppUserModelID: "Yantai.EssayStudio.V1.1"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\Yantai.exe"; WorkingDir: "{app}"; AppUserModelID: "Yantai.EssayStudio.V1.1"; Tasks: desktopicon

[Run]
Filename: "{app}\Yantai.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[Code]
function DefaultInstallDir(Param: String): String;
var
  SetupDir: String;
begin
  SetupDir := ExpandConstant('{src}');
  if FileExists(SetupDir + '\Yantai.exe') and DirExists(SetupDir + '\_internal') then
    Result := SetupDir
  else
    Result := ExpandConstant('{localappdata}\Programs\Yantai');
end;
