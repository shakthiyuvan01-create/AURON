; Inno Setup script for AURON. Wraps the PyInstaller folder dist\AURON into
; dist\installer\AURON-Setup.exe.
;
;   iscc /DAppVersion=1.0.42 packaging\windows\auron.iss
;
; Installs per user into %LOCALAPPDATA%\Programs\AURON, so no admin prompt and
; AURON can keep writing its settings and memory next to AURON.exe like it does
; in a source checkout. Re-running a newer AURON-Setup.exe upgrades in place
; and keeps the user's keys, memory and persona files.
;
; Silent upgrade (used by the auto-updater):
;   AURON-Setup.exe /SILENT /SUPPRESSMSGBOXES /NORESTART

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "AURON"
#define AppExe "AURON.exe"
#define SrcDir "..\..\dist\AURON"

[Setup]
AppId={{642360FA-4EFE-4BAE-954E-A6B46BBC9EBA}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=AURON
AppPublisherURL=https://github.com/shakthiyuvan01-create/Ira-V1.0
AppSupportURL=https://github.com/shakthiyuvan01-create/Ira-V1.0/issues
AppUpdatesURL=https://github.com/shakthiyuvan01-create/Ira-V1.0/releases/latest
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\dist\installer
OutputBaseFilename=AURON-Setup
SetupIconFile=..\..\Application\assets\logo\auron.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Start AURON when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked
Name: "voice"; Description: "Download AURON's offline voice now (about 330 MB)"; GroupDescription: "Downloads (needs internet):"
Name: "browser"; Description: "Download the browser AURON uses for web tasks (about 150 MB)"; GroupDescription: "Downloads (needs internet):"

[InstallDelete]
; Drop compiled leftovers from an older version before copying the new one.
Type: filesandordirs; Name: "{app}\_internal"
; AURON used to be called IRA (same AppId, so it upgrades in place): remove the
; old executable and shortcuts so only the AURON ones are left.
Type: files; Name: "{app}\IRA.exe"
Type: files; Name: "{autoprograms}\IRA.lnk"
Type: files; Name: "{autoprograms}\IRA (with log window).lnk"
Type: files; Name: "{autodesktop}\IRA.lnk"

[Files]
; Everything except the files users edit; those are only written on first install.
Source: "{#SrcDir}\*"; DestDir: "{app}"; Excludes: "core\persona\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SrcDir}\core\persona\*"; DestDir: "{app}\core\persona"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autoprograms}\{#AppName} (with log window)"; Filename: "{app}\{#AppExe}"; Parameters: "--console"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; Old "start at sign-in" entry from when AURON was called IRA.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "IRA"; Flags: deletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AURON"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--setup-voice"; StatusMsg: "Downloading AURON's offline voice (about 330 MB)..."; Flags: runhidden waituntilterminated; Tasks: voice
Filename: "{app}\{#AppExe}"; Parameters: "-m playwright install chromium"; StatusMsg: "Downloading the browser AURON uses for web tasks..."; Flags: runhidden waituntilterminated; Tasks: browser
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\core\__pycache__"
