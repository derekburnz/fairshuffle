; Inno Setup script for FairShuffle's installer (D15 C, #163). Build it through
; scripts/build_exe.py --installer, which first builds dist\FairShuffle with PyInstaller and then
; runs ISCC.exe (Inno Setup 6's compiler) on this file with the version and folders defined:
;
;     uv run --group build python scripts/build_exe.py --zip --installer
;
; The installer is per user: it needs no admin rights (no UAC prompt), installs into
; %LOCALAPPDATA%\Programs\FairShuffle and adds a Start menu shortcut, so FairShuffle starts like
; any Windows app, with no command prompt window (Derek's v1.0 requirement). FairShuffle.exe is
; built windowed (console=False in fairshuffle.spec). The uninstaller removes the app and the
; "start with Windows" entry; the user's settings, backups, logs and saved sign-in stay, as with
; most Windows apps, and the README says where they are.

#ifndef AppVersion
  #error Define AppVersion, for example /DAppVersion=1.0.0
#endif
#ifndef SourceDir
  #error Define SourceDir, the PyInstaller folder that holds FairShuffle.exe
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

#define AppName "FairShuffle"
#define AppExe "FairShuffle.exe"
; FairShuffle holds this named mutex while it runs (src/fairshuffle/update/installer.py). Never change it.
#define RunningMutex "FairShuffle.Running"

[Setup]
; AppId names this app to Windows across versions, so an upgrade replaces the old copy. Never change it.
AppId={{FE332745-E201-4D8C-BD8D-A69DA432B81C}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL=https://github.com/derekburnz/fairshuffle
AppSupportURL=https://github.com/derekburnz/fairshuffle/issues
AppUpdatesURL=https://github.com/derekburnz/fairshuffle/releases
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
; Per user, no admin rights: {autopf} is then %LOCALAPPDATA%\Programs.
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableDirPage=auto
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\LICENSE
SetupIconFile=..\assets\icons\fairshuffle.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-{#AppVersion}-setup
; A running FairShuffle holds its files open: Windows' Restart Manager asks it to close first.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Everything PyInstaller built. No .env of any kind: the setup window asks for the Client ID (D17 A).
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: ".env*"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "A true shuffle for your Spotify playlists"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; Settings > "Start FairShuffle when I sign in to Windows" writes this value (#173). Setup never
; creates it (ValueType none); the uninstaller removes it so Windows doesn't try to start a removed app.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue
; Windows' own Startup page keeps its on or off switch for that value here; remove it with the value.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; An in-app update (V1-4) runs this installer with /SILENT /RELAUNCH=1: start the new FairShuffle
; once the files are in place, as the user who pressed "Update now".
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: RelaunchAfterUpdate

[Code]
function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

function RelaunchAfterUpdate: Boolean;
begin
  Result := WizardSilent and RelaunchRequested;
end;

// FairShuffle starts this installer and then quits. Wait up to 30 seconds for it to finish
// quitting, so its files are free to replace; after that Restart Manager (/CLOSEAPPLICATIONS)
// asks it to close as it would any app.
function InitializeSetup: Boolean;
var
  Waited: Integer;
begin
  Result := True;
  if RelaunchRequested then
  begin
    Waited := 0;
    while CheckForMutexes('{#RunningMutex}') and (Waited < 30000) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
end;
