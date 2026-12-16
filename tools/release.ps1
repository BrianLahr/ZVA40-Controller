<#
.SYNOPSIS
  Gera uma versão do ZVA40 Controller: testes, executável, instaladores e latest.json.
  Opcionalmente publica no canal de atualização (pasta de rede e/ou release do GitHub).

.EXAMPLE
  # Só gerar (nada é publicado):
  .\tools\release.ps1

  # Gerar também o instalador com NI-VISA (para computadores novos):
  .\tools\release.ps1 -WithVISA

  # Gerar e publicar numa pasta de rede (canal de atualização do laboratório):
  .\tools\release.ps1 -PublishFolder "\\servidor\lab\ZVA40Controller"

  # Gerar e publicar como release num repositório PÚBLICO do GitHub:
  .\tools\release.ps1 -GitHubRepo "BrianLahr/ZVA40-Controller-releases"

.NOTES
  Antes de gerar: atualize __version__ em zva40ctl\__init__.py e escreva a seção
  "## <versão>" no CHANGELOG.md (vira o texto de "Novidades" no programa).
#>
param(
    [switch]$WithVISA,
    [switch]$SkipTests,
    [switch]$TestBuild,
    [string]$PublishFolder = "",
    [string]$GitHubRepo = ""
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$init = Get-Content "zva40ctl\__init__.py" -Raw
if ($init -notmatch '__version__\s*=\s*"([^"]+)"') { throw "Versão não encontrada em zva40ctl\__init__.py" }
$version = $Matches[1]
$nums = @([regex]::Matches($version, '\d+') | ForEach-Object { $_.Value })
while ($nums.Count -lt 4) { $nums += "0" }
$versionNum = ($nums[0..3] -join ".")
Write-Host "== ZVA40 Controller $version ==" -ForegroundColor Cyan

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Ambiente .venv não encontrado. Veja o README (Rodar a partir do código)." }

if (-not $SkipTests) {
    Write-Host "-- testes"
    & $py -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Os testes falharam; nada foi gerado." }
}

Write-Host "-- executável (PyInstaller)"
& (Join-Path $root ".venv\Scripts\pyinstaller.exe") --noconfirm --clean --log-level WARN ZVA40_Controller.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou." }

$iscc = @(
    (Get-Command iscc.exe -ErrorAction SilentlyContinue | ForEach-Object Source),
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) não encontrado. Instale com: winget install JRSoftware.InnoSetup" }

function Build-Installer([int]$visa, [int]$test) {
    & $iscc /Q "/DMyAppVersion=$version" "/DMyAppVersionNum=$versionNum" "/DWithVISA=$visa" "/DTestBuild=$test" instalar.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup falhou." }
}

Write-Host "-- instalador"
if ($TestBuild) {
    Build-Installer 0 1
    $setup = "Installer\TESTE_ZVA40_Controller_Setup_$version.exe"
} else {
    Build-Installer 0 0
    $setup = "Installer\ZVA40_Controller_Setup_$version.exe"
}
$extra = @()
if ($WithVISA) {
    if (-not (Test-Path "NI4882_1760f0\setup.exe")) { throw "Pasta NI4882_1760f0 não encontrada na raiz do projeto." }
    Write-Host "-- instalador com NI-VISA (demora alguns minutos)"
    Build-Installer 1 0
    $extra += "Installer\ZVA40_Controller_Setup_${version}_com_NI-VISA.exe"
}

# --- manifesto do canal de atualização -----------------------------------------
$notes = ""
if (Test-Path "CHANGELOG.md") {
    $cl = Get-Content "CHANGELOG.md" -Raw -Encoding UTF8
    $m = [regex]::Match($cl, "(?ms)^##\s*\[?$([regex]::Escape($version))\]?[^\r\n]*\r?\n(.*?)(?=^##\s|\z)")
    if ($m.Success) { $notes = $m.Groups[1].Value.Trim() }
}
$file = Get-Item $setup
$manifest = [ordered]@{
    version   = $version
    installer = $file.Name
    sha256    = (Get-FileHash $file.FullName -Algorithm SHA256).Hash.ToLower()
    size      = $file.Length
    notes     = $notes
    published = (Get-Date -Format "yyyy-MM-dd")
}
$json = $manifest | ConvertTo-Json
$latest = Join-Path $root "Installer\latest.json"
[IO.File]::WriteAllText($latest, $json, (New-Object Text.UTF8Encoding($false)))
Write-Host "-- gerado:" -ForegroundColor Green
(@($setup, $latest) + $extra) | Get-Item | ForEach-Object { "   {0}  ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB) }

# --- publicação (só se pedida) -----------------------------------------------------
if ($PublishFolder) {
    Write-Host "-- publicando em $PublishFolder"
    New-Item -ItemType Directory -Force $PublishFolder | Out-Null
    Copy-Item $setup $PublishFolder -Force
    foreach ($e in $extra) { Copy-Item $e $PublishFolder -Force }
    Copy-Item $latest $PublishFolder -Force   # por último: só anuncia depois do instalador copiado
}
if ($GitHubRepo) {
    Write-Host "-- criando release v$version em $GitHubRepo"
    $notesFile = Join-Path $env:TEMP "zva40_notes_$version.md"
    [IO.File]::WriteAllText($notesFile, ($(if ($notes) { $notes } else { "Versão $version" })), (New-Object Text.UTF8Encoding($false)))
    gh release create "v$version" --repo $GitHubRepo --title "ZVA40 Controller $version" --notes-file $notesFile $setup $latest @extra
    if ($LASTEXITCODE -ne 0) { throw "gh release create falhou." }
}
Write-Host "Pronto." -ForegroundColor Green
