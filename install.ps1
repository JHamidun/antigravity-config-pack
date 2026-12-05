<#
.SYNOPSIS
    Installs Antigravity Full Pack v7.6.
.DESCRIPTION
    Backs up existing configuration, copies configuration files, skills, and bridge scripts to the target user home directory, generates hook configurations, installs Python requirements, and initializes the memory engine.
.PARAMETER TargetHome
    Target user home directory (defaults to $env:USERPROFILE).
.PARAMETER SkipPip
    Skip Python dependency installation.
#>
param(
    [string]$TargetHome = $env:USERPROFILE,
    [switch]$SkipPip
)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Installing Antigravity Full Pack v7.6" -ForegroundColor Cyan
Write-Host " Target Home: $TargetHome" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Detect Python
$PythonExe = "python"
try {
    $pyVersion = & $PythonExe --version 2>&1
    Write-Host "[OK] Detected Python: $pyVersion" -ForegroundColor Green
} catch {
    Write-Error "Python 3.10+ is required but not found in PATH."
    exit 1
}

# 2. Backup existing config/bridge if present
$GeminiDir = Join-Path $TargetHome ".gemini"
$BackupDir = Join-Path $GeminiDir "backups\pre-pack-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
if (Test-Path $GeminiDir) {
    Write-Host "[*] Backing up existing .gemini directory to $BackupDir..." -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    Copy-Item -Path (Join-Path $GeminiDir "config") -Destination (Join-Path $BackupDir "config") -Recurse -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $GeminiDir "antigravity-bridge") -Destination (Join-Path $BackupDir "antigravity-bridge") -Recurse -ErrorAction SilentlyContinue
}

# 3. Create target directories
$ConfigDir = Join-Path $GeminiDir "config"
$BridgeDir = Join-Path $GeminiDir "antigravity-bridge"
$SkillsDir = Join-Path $ConfigDir "skills"
$PluginsDir = Join-Path $ConfigDir "plugins"
$StateDir = Join-Path $BridgeDir "state"

New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
New-Item -ItemType Directory -Force -Path $BridgeDir | Out-Null
New-Item -ItemType Directory -Force -Path $SkillsDir | Out-Null
New-Item -ItemType Directory -Force -Path $PluginsDir | Out-Null
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

$PackRoot = $PSScriptRoot

Write-Host "[*] Copying core configuration and GEMINI.md..." -ForegroundColor Yellow
Copy-Item -Path (Join-Path $PackRoot "config\GEMINI.md") -Destination (Join-Path $GeminiDir "GEMINI.md") -Force
Copy-Item -Path (Join-Path $PackRoot "config\GEMINI.md") -Destination (Join-Path $ConfigDir "GEMINI.md") -Force

Write-Host "[*] Copying plugins..." -ForegroundColor Yellow
Copy-Item -Path (Join-Path $PackRoot "plugins\*") -Destination $PluginsDir -Recurse -Force

Write-Host "[*] Copying skills (69 Tier-1 + 268 Tier-2 stubs = 337 skills)..." -ForegroundColor Yellow
Copy-Item -Path (Join-Path $PackRoot "skills\*") -Destination $SkillsDir -Recurse -Force

Write-Host "[*] Copying antigravity-bridge..." -ForegroundColor Yellow
Copy-Item -Path (Join-Path $PackRoot "antigravity-bridge\*") -Destination $BridgeDir -Recurse -Force

# 4. Credentials template
$CredMaster = Join-Path $GeminiDir ".credentials.master.env"
$CredTemplate = Join-Path $PackRoot "config\.credentials.template.env"
if (-not (Test-Path $CredMaster)) {
    if (Test-Path $CredTemplate) {
        Copy-Item -Path $CredTemplate -Destination $CredMaster
        Write-Host "[OK] Created .credentials.master.env from template." -ForegroundColor Green
    }
} else {
    Write-Host "[INFO] .credentials.master.env already exists. Preserving existing keys." -ForegroundColor Cyan
}

# 5. Generate hooks.json (UTF-8 without BOM for PowerShell 5.1 + Python json.loads safety)
$PythonSource = (Get-Command $PythonExe).Source -replace '\\', '/'
$PythonToken = if ($PythonSource -match '\s') { '"' + $PythonSource + '"' } else { $PythonSource }
$BridgeDirEscaped = $BridgeDir -replace '\\', '/'
$HooksJsonPath = Join-Path $PluginsDir "claude-bridge\hooks.json"
$HooksTemplatePath = Join-Path $PluginsDir "claude-bridge\hooks.json.template"

if (Test-Path $HooksTemplatePath) {
    $hooksContent = [System.IO.File]::ReadAllText($HooksTemplatePath, [System.Text.UTF8Encoding]::new($false))
    $hooksContent = $hooksContent.Replace('{{PYTHON_BIN}}', $PythonToken)
    $hooksContent = $hooksContent.Replace('{{BRIDGE_DIR}}', $BridgeDirEscaped)
    [System.IO.File]::WriteAllText($HooksJsonPath, $hooksContent, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[OK] Generated hooks.json (UTF-8 without BOM)." -ForegroundColor Green
}

# 6. Install Python dependencies
if (-not $SkipPip) {
    $ReqPath = Join-Path $PackRoot "requirements.txt"
    if (Test-Path $ReqPath) {
        Write-Host "[*] Installing Python requirements..." -ForegroundColor Yellow
        & $PythonExe -m pip install -r $ReqPath
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Pip install completed with warnings or non-zero exit code."
        }
    }
}

# 7. Initialize memory engine & self-check (scoped to TargetHome)
Write-Host "[*] Initializing memory engine..." -ForegroundColor Yellow
$PrevUserProfile = $Env:USERPROFILE
$PrevHome = $Env:HOME
$PrevState = $Env:AGY_STATE_DIR
try {
    $Env:USERPROFILE = $TargetHome
    $Env:HOME = $TargetHome
    $Env:AGY_STATE_DIR = $StateDir
    & $PythonExe -B (Join-Path $BridgeDir "bin\unified_memory_engine.py") sync
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Memory engine sync returned non-zero exit code."
    }

    Write-Host "[*] Running rules size lint and hooks self-check..." -ForegroundColor Yellow
    & $PythonExe -B (Join-Path $BridgeDir "bin\rules_size_lint.py")
    & $PythonExe -B (Join-Path $BridgeDir "bin\hooks_selfcheck.py")
} finally {
    $Env:USERPROFILE = $PrevUserProfile
    $Env:HOME = $PrevHome
    $Env:AGY_STATE_DIR = $PrevState
}

Write-Host "============================================================" -ForegroundColor Green
Write-Host " Installation Complete Successfully!" -ForegroundColor Green
Write-Host " Next Steps:" -ForegroundColor Green
Write-Host " 1. Edit ~/.gemini/GEMINI.md to set your Owner name & profile." -ForegroundColor Cyan
Write-Host " 2. Add GOOGLE_API_KEY to ~/.gemini/.credentials.master.env if needed." -ForegroundColor Cyan
Write-Host " 3. Verify installation with: python ~/.gemini/antigravity-bridge/bin/agy-bridge.py health" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Green
