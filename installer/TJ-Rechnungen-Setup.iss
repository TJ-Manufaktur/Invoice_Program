; TJ-Rechnungen – Web-Installer
; Lädt die jeweils neueste Programmversion aus den GitHub-Releases herunter,
; prüft die SHA-256-Prüfsumme und installiert sie. Wird auch vom Programm für Updates genutzt.

#define AppName "TJ-Rechnungen"
#define AppPublisher "TJ Manufaktur"
#define AppExe "TJ-Rechnungen.exe"
#define Repo "TJ-Manufaktur/Invoice_Program"
#define ZipName "TJ-Rechnungen-app.zip"
#ifndef SetupVersion
  #define SetupVersion "1.0.0"
#endif

[Setup]
AppId={{CEAF67DA-C8EC-4624-A3A3-01E79A0D7266}
AppName={#AppName}
AppVersion={#SetupVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=https://tj-manufaktur.de
AppSupportURL=https://github.com/{#Repo}
AppUpdatesURL=https://github.com/{#Repo}/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=TJ-Rechnungen-Setup
OutputDir=..\dist-installer
SetupIconFile=..\app\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UsePreviousAppDir=yes

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Verknüpfung auf dem Desktop anlegen"; GroupDescription: "Zusätzliche Verknüpfungen:"

[Dirs]
Name: "{app}"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} deinstallieren"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{#AppName} jetzt starten"; Flags: nowait postinstall

[UninstallDelete]
; Programmdateien wurden heruntergeladen (nicht von Inno kopiert) -> beim Deinstallieren entfernen.
; Deine Daten (Dokumente\TJ-Rechnungen) bleiben IMMER erhalten.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExe}"

[Code]
var
  DownloadPage: TDownloadWizardPage;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  Result := True;
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Programm wird heruntergeladen',
    'Die neueste Version wird von GitHub geladen …', @OnDownloadProgress);
end;

function ExpectedHash(const ShaFile: String): String;
var
  Lines: TArrayOfString;
  S: String;
  P: Integer;
begin
  Result := '';
  if LoadStringsFromFile(ShaFile, Lines) and (GetArrayLength(Lines) > 0) then
  begin
    S := Trim(Lines[0]);
    P := Pos(' ', S);
    if P > 0 then
      S := Copy(S, 1, P - 1);
    Result := Lowercase(S);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Base, Expected, Actual: String;
begin
  Result := True;
  if CurPageID = wpReady then
  begin
    Base := 'https://github.com/{#Repo}/releases/latest/download/';
    DownloadPage.Clear;
    DownloadPage.Add(Base + '{#ZipName}', '{#ZipName}', '');
    DownloadPage.Add(Base + '{#ZipName}.sha256', '{#ZipName}.sha256', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
        Expected := ExpectedHash(ExpandConstant('{tmp}\{#ZipName}.sha256'));
        Actual := Lowercase(GetSHA256OfFile(ExpandConstant('{tmp}\{#ZipName}')));
        if (Expected = '') or (Expected <> Actual) then
        begin
          SuppressibleMsgBox('Die heruntergeladene Datei ist beschädigt (Prüfsumme stimmt nicht). ' +
            'Bitte später erneut versuchen.', mbCriticalError, MB_OK, IDOK);
          Result := False;
        end;
      except
        if DownloadPage.AbortedByUser then
          Log('Download abgebrochen.')
        else
          SuppressibleMsgBox('Download fehlgeschlagen:' #13#10 + GetExceptionMessage +
            #13#10#13#10 'Bitte Internetverbindung prüfen.', mbCriticalError, MB_OK, IDOK);
        Result := False;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;

procedure ExtractApp;
var
  Zip, Dest: String;
  Code: Integer;
begin
  Zip := ExpandConstant('{tmp}\{#ZipName}');
  Dest := ExpandConstant('{app}');
  WizardForm.StatusLabel.Caption := 'Programmdateien werden entpackt …';
  ForceDirectories(Dest);
  { alte Programmdateien entfernen, damit keine Reste älterer Versionen bleiben }
  DelTree(Dest + '\_internal', True, True, True);
  DeleteFile(Dest + '\{#AppExe}');
  if not Exec(ExpandConstant('{sys}\tar.exe'), '-xf "' + Zip + '" -C "' + Dest + '"', '',
              SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
  begin
    { Fallback für ältere Windows-Versionen }
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath ''' +
         Zip + ''' -DestinationPath ''' + Dest + ''' -Force"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  if not FileExists(Dest + '\{#AppExe}') then
    RaiseException('Entpacken fehlgeschlagen – ' + Dest + '\{#AppExe} fehlt.');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    ExtractApp;
end;
