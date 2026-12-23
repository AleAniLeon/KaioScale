; KaioScale Inno Setup 6 Installer Script
; IMPORTANT: Bundles ONLY closed-source compiled native binary + assets + helper scripts.
; Never bundles Python .py sources and NEVER bundles GPL OpenFOAM binaries (downloaded via WSL2 setup).

#define MyAppName "KaioScale"
#define MyAppVersion "1.0.5"
#define MyAppPublisher "KaioScale Engineering"
#define MyAppExeName "KaioScale.exe"
#ifndef DistDir
  #define DistDir "D:\KaioScale\dist\main.dist"
#endif

[Setup]
AppId={{8F9C32E1-7B42-4D9A-B204-91D5A88C1210}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=D:\KaioScale\assets\EULA_IT_EN.txt
SetupIconFile=D:\KaioScale\assets\icon.ico
OutputDir=D:\KaioScale\Output
OutputBaseFilename=KaioScale_Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=force
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "wsl_openfoam"; Description: "Configura automaticamente WSL2 Ubuntu + OpenFOAM v2412 + OpenMPI (scaricamento ufficiale da internet)"; GroupDescription: "Solver CFD Esterno (GPLv3 separato):"

[Files]
; Compiled Closed-Source Native Application (zero .py files)
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Installer WSL/OpenFOAM setup script and technical docs
Source: "D:\KaioScale\installer\setup_wsl_openfoam.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "D:\KaioScale\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Configura Ambiente CFD (WSL2)"; Filename: "powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\installer\setup_wsl_openfoam.ps1"" -AppExe ""{app}\{#MyAppExeName}"""
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\setup_wsl_openfoam.ps1"" -FromApp -AppExe ""{app}\{#MyAppExeName}"""; Tasks: wsl_openfoam; StatusMsg: "Configurazione WSL2 Ubuntu + OpenFOAM v2412 in corso (può richiedere alcuni minuti)..."; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
