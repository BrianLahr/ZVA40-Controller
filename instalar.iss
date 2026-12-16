; ATENÇÃO: valores passados com /D chegam como texto; por isso as comparações com "1".
; =============================================================================
; Instalador do ZVA40 Controller (Inno Setup 6)
;
; Use tools\release.ps1, que passa a versão e gera as duas variantes:
;   ZVA40_Controller_Setup_<versão>.exe              (sem NI-VISA; usado nas atualizações)
;   ZVA40_Controller_Setup_<versão>_com_NI-VISA.exe  (para computadores novos)
;
; O AppId é o mesmo da versão 2.0, então este instalador ATUALIZA a instalação
; existente no mesmo lugar (mesma pasta, atalhos e entrada em "Aplicativos").
;
; Parâmetros extras de linha de comando:
;   /RELAUNCH=1   abre o programa ao terminar (usado pela atualização automática)
; =============================================================================

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef MyAppVersionNum
  #define MyAppVersionNum "0.0.0.0"
#endif
#ifndef WithVISA
  #define WithVISA "0"
#endif
#ifndef TestBuild
  #define TestBuild "0"
#endif

#define MyAppName "ZVA40 Controller"
#define MyAppPublisher "Brian Lahr"
#define MyAppURL "https://github.com/BrianLahr"
#define MyAppExeName "ZVA40_Controller.exe"
; o programa e o visualizador de sessões avulso (atalho próprio)
#define MutexName "ZVA40ControllerMutex,ZVA40ControllerViewerMutex"

[Setup]
#if TestBuild == "1"
; Variante de teste: outra identidade, instala só para o usuário, sem tocar na
; instalação real.
AppId={{6B0F7C55-2E0C-4E8B-9C1E-5A7A1D3B9F01}
AppName={#MyAppName} TESTE
UninstallDisplayName={#MyAppName} TESTE
DefaultDirName={localappdata}\Programs\{#MyAppName} TESTE
PrivilegesRequired=lowest
OutputBaseFilename=TESTE_ZVA40_Controller_Setup_{#MyAppVersion}
#else
AppId={{583998FC-A9C2-4CEA-9CF8-D231D2E49726}
AppName={#MyAppName}
UninstallDisplayName={#MyAppName}
DefaultDirName={autopf}\{#MyAppName}
PrivilegesRequired=admin
#if WithVISA == "1"
OutputBaseFilename=ZVA40_Controller_Setup_{#MyAppVersion}_com_NI-VISA
#else
OutputBaseFilename=ZVA40_Controller_Setup_{#MyAppVersion}
#endif
#endif
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
VersionInfoVersion={#MyAppVersionNum}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoDescription={#MyAppName} {#MyAppVersion} - instalador

UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=assets\icon.ico
OutputDir=Installer
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableReadyPage=no
CloseApplications=yes
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
ShowLanguageDialog=auto

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
brazilianportuguese.AppRunning=O {#MyAppName} está aberto. Feche o programa (termine a medição, se houver uma em andamento) e clique em Repetir.
english.AppRunning={#MyAppName} is running. Close it (finish any measurement in progress) and click Retry.
brazilianportuguese.VisaInstalling=Instalando o NI-VISA (isso pode demorar alguns minutos)...
english.VisaInstalling=Installing NI-VISA (this may take a few minutes)...
brazilianportuguese.VisaMissing=O NI-VISA não foi encontrado neste computador. O {#MyAppName} precisa dele para se comunicar com o VNA.%n%nUse o instalador "com NI-VISA" ou instale o NI-VISA pelo site da NI.
english.VisaMissing=NI-VISA was not found on this computer. {#MyAppName} needs it to talk to the VNA.%n%nUse the installer "with NI-VISA" or install NI-VISA from NI's website.
brazilianportuguese.ViewerName=ZVA40 - Visualizador de sessões
english.ViewerName=ZVA40 - Session viewer
brazilianportuguese.ViewerComment=Rever sessões gravadas: resumo, linha do tempo e animação das curvas
english.ViewerComment=Review recorded sessions: summary, timeline and animated curves

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Remove bibliotecas da versão anterior antes de copiar as novas.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\ZVA40_Controller\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#if WithVISA == "1"
Source: "NI4882_1760f0\*"; DestDir: "{tmp}\NI4882_1760f0"; Flags: ignoreversion recursesubdirs createallsubdirs deleteafterinstall; Check: not VisaInstalled
#endif

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{autoprograms}\{cm:ViewerName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--viewer"; Comment: "{cm:ViewerComment}"

[Run]
#if WithVISA == "1"
Filename: "{tmp}\NI4882_1760f0\setup.exe"; StatusMsg: "{cm:VisaInstalling}"; Flags: waituntilterminated; Check: not VisaInstalled
#endif
; Atualização automática: reabre o programa como o usuário (não como administrador).
Filename: "{app}\{#MyAppExeName}"; Flags: nowait runasoriginaluser; Check: RelaunchRequested
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Code]
function VisaInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\visa64.dll'))
         or FileExists(ExpandConstant('{sys}\visa32.dll'))
         or FileExists(ExpandConstant('{syswow64}\visa32.dll'));
end;

function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

function InitializeSetup: Boolean;
var
  Tries: Integer;
begin
  Result := True;
  { Na atualização automática o programa está fechando: espera até 30 s. }
  if RelaunchRequested then
  begin
    Tries := 0;
    while CheckForMutexes('{#MutexName}') and (Tries < 60) do
    begin
      Sleep(500);
      Tries := Tries + 1;
    end;
  end;
  while CheckForMutexes('{#MutexName}') do
  begin
    if MsgBox(CustomMessage('AppRunning'), mbError, MB_RETRYCANCEL) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not VisaInstalled) then
  begin
    Log('NI-VISA não encontrado após a instalação.');
    if not WizardSilent then
      MsgBox(CustomMessage('VisaMissing'), mbInformation, MB_OK);
  end;
end;
