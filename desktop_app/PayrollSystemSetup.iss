; Step 9.5 -- Inno Setup script.
;
; Takes the onedir folder produced by Step 9.4 (dist\PayrollSystem\) and
; produces a single PayrollSystemSetup.exe that installs to Program
; Files, adds a Start Menu entry (+ optional Desktop icon), and
; registers a proper uninstaller in Add/Remove Programs.
;
; Requires Inno Setup (free): https://jrsoftware.org/isinfo.php
; Build with the Inno Setup Compiler GUI (open this file, click
; Compile), or from the command line:
;     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" desktop_app\PayrollSystemSetup.iss
;
; Must be run AFTER desktop_app\build_windows.bat (Step 9.4) has
; produced dist\PayrollSystem\PayrollSystem.exe -- this script just
; wraps that folder, it doesn't build the app itself.

#define MyAppName "Payroll System"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Payroll System"
#define MyAppExeName "PayrollSystem.exe"

[Setup]
AppId={{B6E1B6C1-4B2B-4B7E-9C1A-7B2C2F6E1A10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
; Per Step 9.0/9.7: installs to Program Files (read-only for regular
; use, which is fine -- the database and config.ini live in
; ProgramData instead, per settings.py's IS_PACKAGED branch, so
; reinstalling/upgrading here never touches user data).
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Not code-signed (Step 9.5 plan note) -- an internal office tool, so
; Windows SmartScreen shows an "unrecognized publisher" warning on
; first install; one click through "More info -> Run anyway" and it's
; done. A code-signing cert would remove this but is overkill here --
; revisit only if this ever needs public distribution.
OutputDir=installer_output
OutputBaseFilename=PayrollSystemSetup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\icon.ico
; Program Files needs admin rights to write to -- standard for a
; per-machine install with a Start Menu / Add-Remove-Programs entry.
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; The entire onedir bundle from Step 9.4 -- PayrollSystem.exe plus its
; _internal\ support folder (Python runtime, Django, templates,
; collected static files, everything). recursesubdirs pulls in
; _internal\ without listing it explicitly.
Source: "..\dist\PayrollSystem\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Explicitly does NOT touch C:\ProgramData\PayrollSystem\ (the database,
; config.ini, and backups\ live there, per Step 9.0/9.2) -- uninstalling
; the app removes the program only. If someone genuinely wants that data
; gone too, per Phase 7.2 that's a manual, deliberate step -- silently
; deleting salary records on uninstall would be exactly the kind of
; surprise Step 9.0's "where the data lives" choice was meant to avoid.
Type: dirifempty; Name: "{app}"
