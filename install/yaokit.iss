; YaoKit 安装包脚本（Win10/11 64 位与 Win7 32 位共用）
; 用 Inno Setup 6 编译（Inno 7 已不支持 Win7）：
;   Win10/11：iscc install\yaokit.iss
;   Win7    ：iscc /DVariant=win7 install\yaokit.iss
; 版本号默认从仓库根 VERSION 读取，也可用 /DMyAppVersion=x.y.z 覆盖。

#ifndef Variant
  #define Variant "win10-11"
#endif

#ifndef MyAppVersion
  #define private VerHandle FileOpen(AddBackslash(SourcePath) + "..\VERSION")
  #if VerHandle
    #define MyAppVersion Trim(FileRead(VerHandle))
    #expr FileClose(VerHandle)
  #else
    ; 读不到 VERSION 就中止编译，绝不用写死的版本号打出一个谎报版本的安装包
    #error 找不到仓库根 VERSION 文件，请用 /DMyAppVersion=x.y.z 显式传入
  #endif
#endif

#define MyAppName "YaoKit"
#define MyAppExeName "YaoKit.exe"

[Setup]
AppId={{8F2C4A1E-6B3D-4E9A-9C7B-1D5A0F8E2C31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
#if Variant == "win7"
AppVerName={#MyAppName} {#MyAppVersion} (Win7)
OutputBaseFilename=YaoKit-Win7-{#MyAppVersion}-setup
WizardStyle=classic
#else
AppVerName={#MyAppName} {#MyAppVersion}
OutputBaseFilename=YaoKit-Win10-11-{#MyAppVersion}-setup
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
#endif
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\release
Compression=lzma2/max
SolidCompression=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=..\build\app.ico

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
#if Variant == "win7"
Source: "..\dist-win7\YaoKit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#else
Source: "..\dist\YaoKit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
