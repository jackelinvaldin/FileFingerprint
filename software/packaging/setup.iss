#define AppName "文件指纹"
#define AppVersion "3.3.0"
#define AppUserModelID "LiuShijie.FileFingerprint.Desktop"
#define ShortcutIcon "FileFingerprint-" + AppVersion + ".ico"
[Setup]
AppId={{6A2FD9C0-5F0C-46F2-A735-234215121800}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=刘世杰
AppComments=基于文件指纹的重复文件检测与清理系统
DefaultDirName={localappdata}\Programs\FileFingerprint
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\交付\{#AppVersion}
OutputBaseFilename=文件指纹_桌面版安装程序_{#AppVersion}_x64
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#ShortcutIcon}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
DisableWelcomePage=yes
DisableDirPage=auto
Uninstallable=not VerificationOnly
CreateUninstallRegKey=not VerificationOnly
VersionInfoDescription=文件指纹桌面版安装程序
VersionInfoVersion={#AppVersion}.0

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; Flags: checkedonce

[InstallDelete]
; Retire interface bundles left by earlier versions. The current ones are copied right after.
Type: files; Name: "{app}\_internal\web\assets\index-*.js"
Type: files; Name: "{app}\_internal\web\assets\index-*.css"
Type: files; Name: "{app}\_internal\web\assets\display-*.woff"
Type: files; Name: "{app}\_internal\web\font.css"
Type: files; Name: "{app}\_internal\web\OFL.txt"

[Files]
Source: "..\dist\FileFingerprint\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\软件说明.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "app.ico"; DestDir: "{app}"; DestName: "{#ShortcutIcon}"; Flags: ignoreversion
Source: "MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\文件指纹"; Filename: "{app}\FileFingerprint.exe"; WorkingDir: "{app}"; IconFilename: "{app}\{#ShortcutIcon}"; IconIndex: 0; AppUserModelID: "{#AppUserModelID}"; Check: not VerificationOnly
Name: "{autodesktop}\文件指纹"; Filename: "{app}\FileFingerprint.exe"; WorkingDir: "{app}"; IconFilename: "{app}\{#ShortcutIcon}"; IconIndex: 0; AppUserModelID: "{#AppUserModelID}"; Check: not VerificationOnly; Tasks: desktopicon
Name: "{autoprograms}\文件指纹使用说明"; Filename: "{app}\软件说明.txt"; Check: not VerificationOnly

[Run]
Filename: "{app}\FileFingerprint.exe"; Description: "打开文件指纹"; Flags: nowait postinstall skipifsilent

[Code]
function VerificationOnly: Boolean;
begin
  Result := ExpandConstant('{param:VERIFY|0}') = '1';
end;

function HasWebView2: Boolean;
var Version: String;
begin
  Result := (RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version) or
             RegQueryStringValue(HKCU, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version)) and
             (Version <> '') and (Version <> '0.0.0.0');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var ResultCode: Integer;
begin
  Result := '';
  if not HasWebView2 then begin
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or not HasWebView2 then
      Result := '桌面界面需要 Microsoft Edge WebView2 运行时。请连接网络后重新安装，安装程序会自动补齐该组件。';
  end;
end;


