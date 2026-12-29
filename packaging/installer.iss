; Inno-Setup-Skript für den Windows-Installer von FotoFeinschliff.
; Wird vom Build-Workflow aufgerufen:
;   iscc /DAppVersion=1.1.0 packaging\installer.iss
; Erwartet den fertigen PyInstaller-Ordner unter dist\FotoFeinschliff.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6E4B7C2A-3F1D-4C8E-9A57-F0E1D2C3B4A5}
AppName=FotoFeinschliff
AppVersion={#AppVersion}
AppVerName=FotoFeinschliff {#AppVersion}
AppPublisher=Michael Fischer
AppCopyright=© Michael Fischer
DefaultDirName={autopf}\FotoFeinschliff
DefaultGroupName=FotoFeinschliff
DisableProgramGroupPage=yes
; Ohne Administratorrechte installierbar (wahlweise für alle Benutzer)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist\installer
OutputBaseFilename=FotoFeinschliff-{#AppVersion}-Setup
SetupIconFile=symbol.ico
UninstallDisplayIcon={app}\FotoFeinschliff.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LIZENZEN.txt

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktop"; Description: "Verknüpfung auf dem Desktop anlegen"; GroupDescription: "Zusätzlich:"
Name: "ordnermenue"; Description: "Im Explorer bei Ordnern »Mit FotoFeinschliff öffnen« anzeigen"; GroupDescription: "Zusätzlich:"

[Files]
Source: "..\dist\FotoFeinschliff\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\FotoFeinschliff"; Filename: "{app}\FotoFeinschliff.exe"
Name: "{group}\FotoFeinschliff – Kommandozeile"; Filename: "{cmd}"; Parameters: "/k ""{app}\fotofeinschliff-cli.exe"" --hilfe"; WorkingDir: "{userdocs}"
Name: "{group}\FotoFeinschliff deinstallieren"; Filename: "{uninstallexe}"
Name: "{autodesktop}\FotoFeinschliff"; Filename: "{app}\FotoFeinschliff.exe"; Tasks: desktop

[Registry]
Root: HKA; Subkey: "Software\Classes\Directory\shell\FotoFeinschliff"; ValueType: string; ValueName: ""; ValueData: "Mit FotoFeinschliff öffnen"; Flags: uninsdeletekey; Tasks: ordnermenue
Root: HKA; Subkey: "Software\Classes\Directory\shell\FotoFeinschliff"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\FotoFeinschliff.exe"; Tasks: ordnermenue
Root: HKA; Subkey: "Software\Classes\Directory\shell\FotoFeinschliff\command"; ValueType: string; ValueName: ""; ValueData: """{app}\FotoFeinschliff.exe"" ""%1"""; Tasks: ordnermenue

[Run]
Filename: "{app}\FotoFeinschliff.exe"; Description: "FotoFeinschliff jetzt starten"; Flags: nowait postinstall skipifsilent

; Hinweis: Das Lernprofil (%APPDATA%\FotoFeinschliff) bleibt bei der
; Deinstallation erhalten, damit bei einer Neuinstallation nichts verloren geht.
