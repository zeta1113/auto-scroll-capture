; Inno Setup 스크립트 — build.py가 /D 옵션으로 버전/경로를 전달한다.
; 직접 컴파일: iscc /DMyAppVersion=1.0.0 installer.iss
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef SrcAppDir
  #define SrcAppDir "build\\dist_app\\ScrollCapture"
#endif
#ifndef SrcCliDir
  #define SrcCliDir "build\\dist_cli\\sccap"
#endif
#ifndef OutDir
  #define OutDir "release"
#endif

#define MyAppName "ScrollCapture"
#define MyAppTitleKo "스크롤 자동 캡처"
#define MyAppPublisher "ScrollCapture"

[Setup]
AppId={{7C1E9B4A-2F3D-4A6B-9C2E-SCROLLCAP0001}
AppName={#MyAppTitleKo}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppTitleKo}
UninstallDisplayName={#MyAppTitleKo} {#MyAppVersion}
OutputDir={#OutDir}
OutputBaseFilename=ScrollCapture_Setup_v{#MyAppVersion}
SetupIconFile=source\icon.ico
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
; 실행 중인 이전 버전을 설치 프로그램이 감지하도록(정중히 닫기 시도)
CloseApplications=yes
RestartApplications=no
; sccap(명령줄)을 어디서나 실행할 수 있도록 PATH 에 설치 폴더 추가
ChangesEnvironment=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 아이콘 만들기"; GroupDescription: "추가 아이콘:"

[InstallDelete]
; 이전 버전의 프로그램 파일(라이브러리)이 섞이지 않게 지우고 새로 설치 — 사용자 파일은 없는 폴더
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; 앱(ScrollCapture.exe + app 폴더): 압축을 푸는 단계가 없어 바로 실행됨
Source: "{#SrcAppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; 명령줄 도구(sccap.exe + _internal 폴더)
Source: "{#SrcCliDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
Root: HKLM; Subkey: "SYSTEM\CurrentControlSet\Control\Session Manager\Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Check: NeedsAddPath(ExpandConstant('{app}'))

[Icons]
Name: "{group}\{#MyAppTitleKo}"; Filename: "{app}\ScrollCapture.exe"
Name: "{group}\{cm:UninstallProgram,{#MyAppTitleKo}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppTitleKo}"; Filename: "{app}\ScrollCapture.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ScrollCapture.exe"; Description: "실행"; Flags: nowait postinstall skipifsilent
; 앱 안에서 시작한 자동 업데이트(/SILENT): 설치가 끝나면 앱을 다시 실행(관리자 권한 없이)
Filename: "{app}\ScrollCapture.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

[Code]
const
  EnvKey = 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment';

function NeedsAddPath(Dir: string): Boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;

procedure RemovePath(Dir: string);
var
  P: string;
  I: Integer;
begin
  if not RegQueryStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', P) then
    exit;
  I := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(P) + ';');
  if I = 0 then
    exit;
  { I 는 ';'+P 기준 위치 → P 에서 Dir 과 앞의 ';' 를 지운다 }
  if I > 1 then
    Delete(P, I - 1, Length(Dir) + 1)
  else
    Delete(P, 1, Length(Dir) + 1);
  RegWriteExpandStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', P);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemovePath(ExpandConstant('{app}'));
end;

procedure KillRunningApp;
var
  ResultCode: Integer;
begin
  { 실행 중인 이전 버전을 강제 종료(파일 잠금 해제) }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ScrollCapture.exe',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM sccap.exe',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(600);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  KillRunningApp;   { 파일 복사 직전에 종료 }
  Result := '';
end;

function InitializeUninstall(): Boolean;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ScrollCapture.exe',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  { 시작 시 실행(현재 사용자) 등록도 지움 }
  RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run',
                 'ScrollCapture');
  Sleep(400);
  Result := True;
end;
