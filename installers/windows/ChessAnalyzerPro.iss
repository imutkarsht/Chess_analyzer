; ==============================================================================
; Chess Analyzer Pro - Inno Setup 6 Installer Script
; ==============================================================================
; Requirements:
;   - Inno Setup 6.x  (https://jrsoftware.org/isinfo.php)
;   - PyInstaller build output in: ..\..\dist\ChessAnalyzerPro\
;   - logo.ico placed at: ..\..\assets\images\logo.ico
;
; To build: Right-click this .iss file -> Compile  (or run iscc.exe from CLI)
; ==============================================================================

#define AppName        "Chess Analyzer Pro"
#ifndef AppVersion
  ; Dynamically extract APP_VERSION from src/constants.py if not passed via /DAppVersion
  #define FileHandle = FileOpen("..\..\src\constants.py")
  #if FileHandle
    #define Line = ""
    #for {; !FileEof(FileHandle) && !Defined(AppVersion); } \
      Line = FileRead(FileHandle), \
      Pos("APP_VERSION", Line) ? (AppVersion = Copy(Line, Pos('"', Line) + 1, RPos('"', Line) - Pos('"', Line) - 1)) : 0
    #expr FileClose(FileHandle)
  #endif
#endif
#ifndef AppVersion
  #error "AppVersion could not be detected from src/constants.py. Pass /DAppVersion=X.X.X to ISCC."
#endif
#define AppPublisher   "imutkarsht"
#define AppURL         "https://github.com/imutkarsht/Chess_analyzer"
#define AppExeName     "ChessAnalyzerPro.exe"
#define AppId          "{{A3F2C1D4-7B8E-4A5F-9C6D-1E2F3A4B5C6D}"
; ^^^ Keep this GUID stable across versions so Windows uninstalls the old version cleanly.

[Setup]
; -- Identity
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases

; -- Install paths
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes

; -- Output
OutputDir=Output
OutputBaseFilename=ChessAnalyzerPro-{#AppVersion}-Windows-Setup
SetupIconFile=..\..\assets\images\logo.ico

; -- Compression (lzma2/ultra gives best ratio for PyInstaller bundles)
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes

; -- UI
WizardStyle=modern
WizardResizable=yes
ShowLanguageDialog=no

; -- Privileges (ask only for per-user install; no UAC if not needed)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

; -- Uninstall
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}

; -- Misc
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; Optional checkboxes in the installer wizard
Name: "desktopicon";    Description: "{cm:CreateDesktopIcon}";    GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 6.1; Check: not IsAdminInstallMode

[Files]
; -----------------------------------------------------------------------
; PyInstaller COLLECT output  (the entire dist\ChessAnalyzerPro\ folder)
; -----------------------------------------------------------------------
Source: "..\..\dist\ChessAnalyzerPro\*"; \
    DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; LICENSE file shown in the installer
Source: "..\..\LICENSE"; \
    DestDir: "{app}"; \
    Flags: ignoreversion

[Icons]
; Start-menu shortcut
Name: "{group}\{#AppName}";         Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

; Desktop shortcut (optional task)
Name: "{autodesktop}\{#AppName}";   Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon

; Quick-launch shortcut (optional task)
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: quicklaunchicon

[Run]
; Offer to launch the app after installation completes
Filename: "{app}\{#AppExeName}"; \
    Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; User data lives in %APPDATA%\ChessAnalyzerPro and is only removed if the
; user explicitly confirms during interactive uninstall (see [Code] below).

[Code]
// ---------------------------------------------------------------------------
// Optional: detect if a previous version is running and warn the user
// ---------------------------------------------------------------------------
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent()) then
  begin
    DataDir := ExpandConstant('{userappdata}\ChessAnalyzerPro');
    if DirExists(DataDir) then
    begin
      if MsgBox(
        'Do you also want to delete your saved games, analysis history, and settings?' + #13#10 +
        '(' + DataDir + ')',
        mbConfirmation,
        MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
