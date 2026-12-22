[Setup]
AppId=ar-condicionado-lg
AppName=Ar-condicionado
AppVersion=1.0
AppPublisher=lucasdias-abreu
DefaultDirName={localappdata}\Programs\ar-lg
PrivilegesRequired=lowest
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
SourceDir=..
OutputDir=saida
OutputBaseFilename=Instalar-Ar-Condicionado
SetupIconFile=pacote\ar.ico
UninstallDisplayIcon={app}\ar.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktop"; Description: "{cm:CreateDesktopIcon}"

[Files]
Source: "pacote\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Ar-condicionado"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\ar.ico"
Name: "{autodesktop}\Ar-condicionado"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\ar.ico"; Tasks: desktop

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,Ar-condicionado}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-Process pythonw -ErrorAction Ignore | Where-Object Path -like '{app}\*' | Stop-Process -Force"""; Flags: runhidden waituntilterminated; RunOnceId: "fechar"
Filename: "reg.exe"; Parameters: "delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v ar-lg /f"; Flags: runhidden; RunOnceId: "inicio"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{userappdata}\ar-lg-dados"

[Code]
// fecha o app antes de reinstalar por cima
function PrepareToInstall(var NeedsRestart: Boolean): String;
var R: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-Process pythonw -ErrorAction Ignore | Where-Object Path -like ''' + ExpandConstant('{app}') + '\*'' | Stop-Process -Force"', '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
