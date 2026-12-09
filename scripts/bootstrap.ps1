<#
.SYNOPSIS
    Sets the platform up on a fresh machine, or brings it up to date (docs\VDI-SETUP.md).

.DESCRIPTION
    Eight stages. Each stops the script with a plain message if it fails, and each skips work already done, so the
    script is safe to run again at any time:

      1. Preflight: tools, package sources, RUNS_DIR     always runs (seconds)
      2. The Python virtual environment, backend\.venv   skipped when it exists
      3. Python dependencies                             skipped when requirements.lock, PIP_INDEX_URL and the
                                                         Python version are unchanged since the last install
      4. Preflight: the database                         always runs (seconds)
      5. Frontend: frontend\.env and dependencies        .env written only when missing; npm ci skipped when
                                                         package-lock.json and NPM_REGISTRY are unchanged. When
                                                         ENABLED_TECH_STACKS names npm: the same for the React code
                                                         analyzer, techstacks\npm\analyzer
      6. The six C# step programs, built and published   each skipped when its sources, the SDK version and
                                                         NUGET_SOURCES are unchanged since it was published
      7. Migration into DB_SCHEMA                        alembic upgrade head; nothing to do when at head
      8. Seed: platform configuration and the catalog    a reseed changes only what changed (CLAUDE.md rule 10);
                                                         then the database records this platform version

    Stages 7 and 8 change the database, so only the admin's bootstrap runs them (and a first installation's, before
    any admin exists). A developer's checks that this copy is at the database's platform version instead, and stops
    with a plain message when it is not: pull the update when the admin has updated; ask the admin to update first
    when this copy is newer (app\platform_version.py; docs\VDI-SETUP.md, "Updating the platform").

    What a stage last did is recorded in a small stamp file beside its output (backend\.venv\.bootstrap-stamp,
    frontend\node_modules\.bootstrap-stamp, steps\step-003-fingerprinting\publish\...\.bootstrap-stamp). -Force
    ignores the stamps.

    Reads backend\.env (copy backend\.env.example and fill it in first). DB_USER and DB_PASSWORD may come from the
    environment instead; they are never printed.

.PARAMETER Python
    The Python 3.11 to 3.14 to create the virtual environment with: a full path, or a command. Default: PYTHON in
    backend\.env, else python on PATH. When backend\.env sets DOTNET_ROOT, that .NET is used for every stage.

.PARAMETER Stage
    Run only this stage (1 to 8). Stages 3, 4, 7 and 8 need the virtual environment from stage 2.

.PARAMETER Force
    Redo the work of each stage run, even when its stamp says it is up to date. Stage 2 still keeps an existing
    virtual environment: delete backend\.venv to rebuild it.

.EXAMPLE
    .\scripts\bootstrap.ps1
.EXAMPLE
    .\scripts\bootstrap.ps1 -Python C:\MP\tools\python314\python.exe
.EXAMPLE
    .\scripts\bootstrap.ps1 -Stage 6 -Force
#>
[CmdletBinding()]
param(
    [string]$Python = '',
    [ValidateRange(0, 8)][int]$Stage = 0,
    [switch]$Force
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$steps = Join-Path $root 'steps\step-003-fingerprinting'
$venv = Join-Path $backend '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'

function Run([int]$n) { return ($Stage -eq 0 -or $Stage -eq $n) }
function Header([int]$n, [string]$what) {
    Write-Host ''
    Write-Host "== $n. $what" -ForegroundColor Cyan
    $script:stageStart = Get-Date
}
function Done([string]$what) {
    $seconds = [int]((Get-Date) - $script:stageStart).TotalSeconds
    Write-Host "$what ($seconds s)"
}
function Fail([int]$n, [string]$why) {
    Write-Host "Stage $n failed: $why" -ForegroundColor Red
    Write-Host "Fix the cause, then run this stage again: .\scripts\bootstrap.ps1 -Stage $n"
    exit $n
}
function EnvValue([string]$name) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) { return $value }
    $file = Join-Path $backend '.env'
    if (Test-Path $file) {
        foreach ($line in Get-Content $file) {
            if ($line -match "^\s*$name\s*=\s*(.*?)\s*$") { return $Matches[1].Trim('"').Trim("'") }
        }
    }
    return ''
}
# TextHash, FilesHash and the step programs: shared with run-suites.ps1, which checks they are current.
. (Join-Path $PSScriptRoot 'step-programs.ps1')
function Stamped([string]$file, [string]$value) {
    return (-not $Force) -and (Test-Path $file) -and ((Get-Content $file -Raw).Trim() -eq $value)
}
function Stamp([string]$file, [string]$value) { Set-Content -Path $file -Value $value -Encoding ascii }
function NeedVenv([int]$n) {
    if (-not (Test-Path $venvPython)) { Fail $n 'backend\.venv does not exist yet. Run stage 2 first: .\scripts\bootstrap.ps1 -Stage 2' }
}

if (-not (Test-Path (Join-Path $backend '.env'))) {
    Write-Host 'backend\.env does not exist. Copy backend\.env.example to backend\.env and fill it in (docs\VDI-SETUP.md: backend\.env).' -ForegroundColor Red
    exit 9
}
if (-not $Python) { $Python = EnvValue 'PYTHON' }
if (-not $Python) { $Python = 'python' }
Write-Host "Python: $Python"
$dotnetRoot = EnvValue 'DOTNET_ROOT'
if ($dotnetRoot) {
    if (-not (Test-Path (Join-Path $dotnetRoot 'dotnet.exe'))) {
        Write-Host "DOTNET_ROOT $dotnetRoot has no dotnet.exe. Set it to the folder .NET was installed into, or leave it empty (docs\VDI-SETUP.md: Account settings)." -ForegroundColor Red
        exit 9
    }
    # As the backend does (app.config.apply_dotnet_root): this SDK first on PATH, its runtime through DOTNET_ROOT.
    $env:DOTNET_ROOT = $dotnetRoot
    $env:PATH = "$dotnetRoot;$env:PATH"
    Write-Host ".NET: DOTNET_ROOT $dotnetRoot"
}
if (Test-Path -LiteralPath $Python) { $pythonExe = $Python; $pythonArgs = @() }
else {
    $pythonParts = $Python -split ' '
    $pythonExe = $pythonParts[0]
    $pythonArgs = @($pythonParts | Select-Object -Skip 1)
}
$started = Get-Date

if (Run 1) {
    Header 1 'Preflight: tools, package sources, RUNS_DIR'
    & $pythonExe @pythonArgs (Join-Path $PSScriptRoot 'preflight.py') --no-database
    if ($LASTEXITCODE -ne 0) { Fail 1 'a prerequisite is missing (listed above as MISSING).' }
    Done 'all present'
}

if (Run 2) {
    Header 2 'Python virtual environment'
    if (Test-Path $venvPython) {
        Done "backend\.venv exists ($(& $venvPython -c 'import sys; print(sys.version.split()[0])')); kept. Delete it to rebuild with another Python"
    } else {
        & $pythonExe @pythonArgs -m venv $venv
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) { Fail 2 "could not create backend\.venv with '$Python'." }
        Done "created backend\.venv ($(& $venvPython -c 'import sys; print(sys.version.split()[0])'))"
    }
}

if (Run 3) {
    Header 3 'Python dependencies'
    NeedVenv 3
    $index = EnvValue 'PIP_INDEX_URL'
    # The exact versions the full suite passed with (scripts\lock_requirements.py), never ranges resolved afresh.
    $requirements = Join-Path $backend 'requirements.lock'
    $stampFile = Join-Path $venv '.bootstrap-stamp'
    $want = TextHash "$((Get-FileHash -Algorithm SHA256 $requirements).Hash)|$index|$(& $venvPython -c 'import sys; print(sys.version)')"
    if (Stamped $stampFile $want) {
        Done 'up to date: requirements.lock unchanged since the last install'
    } else {
        $pipArgs = @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '--only-binary=:all:', '-r', $requirements)
        if ($index) { $pipArgs += @('--index-url', $index); Write-Host "from $index" }
        & $venvPython @pipArgs
        if ($LASTEXITCODE -ne 0) { Fail 3 'pip could not install backend\requirements.lock from wheels (see the message above).' }
        Stamp $stampFile $want
        Done 'installed'
    }
}

if (Run 4) {
    Header 4 'Preflight: the database'
    NeedVenv 4
    & $venvPython (Join-Path $PSScriptRoot 'preflight.py') --database
    if ($LASTEXITCODE -ne 0) { Fail 4 'the database is not reachable, or this login cannot create the schema (listed above as MISSING).' }
    Done 'all present'
}

if (Run 5) {
    Header 5 'Frontend: frontend\.env and dependencies'
    $frontendEnv = Join-Path $frontend '.env'
    if (-not (Test-Path $frontendEnv)) {
        $apiHost = if (EnvValue 'API_HOST') { EnvValue 'API_HOST' } else { '127.0.0.1' }
        $apiPort = if (EnvValue 'API_PORT') { EnvValue 'API_PORT' } else { '8001' }
        Set-Content -Path $frontendEnv -Value "VITE_API_BASE_URL=http://${apiHost}:${apiPort}" -Encoding ascii
        Write-Host "wrote frontend\.env: the backend at http://${apiHost}:${apiPort}"
    } else { Write-Host 'frontend\.env exists; kept' }
    $registry = EnvValue 'NPM_REGISTRY'
    $stampFile = Join-Path $frontend 'node_modules\.bootstrap-stamp'
    $want = TextHash "$((Get-FileHash -Algorithm SHA256 (Join-Path $frontend 'package-lock.json')).Hash)|$registry"
    if (Stamped $stampFile $want) {
        Done 'up to date: package-lock.json unchanged since the last npm ci'
    } else {
        Push-Location $frontend
        try {
            $npmArgs = @('ci', '--no-audit', '--no-fund')
            if ($registry) { $npmArgs += @('--registry', $registry); Write-Host "from $registry" }
            & npm @npmArgs
            if ($LASTEXITCODE -ne 0) { Fail 5 'npm ci failed (see the message above).' }
        } finally { Pop-Location }
        Stamp $stampFile $want
        Done 'installed'
    }

    # The React code analyzer (techstacks\npm\analyzer: the TypeScript compiler API), only where the npm tech stack is
    # switched on. Without it the React code signals are not looked for and their items stay not checked.
    $enabledStacks = ((EnvValue 'ENABLED_TECH_STACKS') -split ',' | ForEach-Object { $_.Trim().ToLower() })
    if ($enabledStacks -contains 'npm') {
        $analyzer = Join-Path $root 'techstacks\npm\analyzer'
        $analyzerStamp = Join-Path $analyzer 'node_modules\.bootstrap-stamp'
        $analyzerLock = Join-Path $analyzer 'package-lock.json'
        if (-not (Test-Path $analyzerLock)) { Fail 5 'techstacks\npm\analyzer\package-lock.json is missing.' }
        $analyzerWant = TextHash "$((Get-FileHash -Algorithm SHA256 $analyzerLock).Hash)|$registry"
        if (Stamped $analyzerStamp $analyzerWant) {
            Write-Host 'React code analyzer: up to date'
        } else {
            Push-Location $analyzer
            try {
                $analyzerArgs = @('ci', '--no-audit', '--no-fund')
                if ($registry) { $analyzerArgs += @('--registry', $registry) }
                & npm @analyzerArgs
                if ($LASTEXITCODE -ne 0) { Fail 5 'npm ci of the React code analyzer (techstacks\npm\analyzer) failed (see the message above).' }
            } finally { Pop-Location }
            Stamp $analyzerStamp $analyzerWant
            Write-Host 'React code analyzer: installed'
        }
    }
}

if (Run 6) {
    Header 6 'C# step programs: build and publish'
    $sourceArgs = @()
    foreach ($source in ((EnvValue 'NUGET_SOURCES') -split ',' | Where-Object { $_.Trim() })) { $sourceArgs += @('--source', $source.Trim()) }
    if ($sourceArgs.Count -gt 0) { Write-Host "restoring from $((EnvValue 'NUGET_SOURCES'))" }
    Push-Location $steps
    try {
        $sdk = (& dotnet --version 2>$null)
        if ($LASTEXITCODE -ne 0 -or -not $sdk) { Fail 6 'dotnet was not found, or no SDK fits global.json (run preflight).' }
        Write-Host "SDK $sdk"
        $want = Get-StepProgramsWant -Root $root -Sdk $sdk -NugetSources (EnvValue 'NUGET_SOURCES')
        $programs = $StepPrograms
        $published = 0
        foreach ($p in $programs) {
            $stampFile = Join-Path $p[1] ".bootstrap-stamp-$($p[0])"
            $exe = Join-Path $p[1] $p[2]
            if ((Test-Path $exe) -and (Stamped $stampFile $want)) { Write-Host "  $($p[0]): up to date"; continue }
            Write-Host "  $($p[0]) -> $($p[1])"
            & dotnet publish (Join-Path 'src' $p[0]) -c Release -o $p[1] -nologo -v quiet @sourceArgs | Out-Null
            if ($LASTEXITCODE -ne 0) { Fail 6 "dotnet publish of $($p[0]) failed. Run it by hand to see why: cd steps\step-003-fingerprinting; dotnet publish src\$($p[0]) -c Release -o $($p[1])" }
            if (-not (Test-Path $exe)) { Fail 6 "dotnet publish of $($p[0]) did not produce $exe." }
            Stamp $stampFile $want
            $published++
        }
    } finally { Pop-Location }
    Done "$published published, $($programs.Count - $published) up to date"
}

# Only the admin's bootstrap (or a first installation's, before any admin exists) migrates and seeds; a developer's
# never changes the database: it checks that this copy is at the database's version (app.platform_version).
$script:gate = $null
function Gate([int]$n) {
    if ($null -ne $script:gate) { return $script:gate }
    Push-Location $backend
    try {
        & $venvPython -m app.platform_version gate | Out-Host
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    if ($code -eq 1) { Fail $n 'this copy is not at the database''s platform version (said above; docs\VDI-SETUP.md, "Updating the platform").' }
    if ($code -ne 0 -and $code -ne 10) { Fail $n 'python -m app.platform_version gate failed (see the message above).' }
    $script:gate = $code
    return $code
}

if (Run 7) {
    Header 7 'Migration'
    NeedVenv 7
    if ((Gate 7) -eq 10) {
        Done 'nothing to do: the database is at this version'
    } else {
        Push-Location $backend
        try {
            & $venvPython -m alembic upgrade head
            if ($LASTEXITCODE -ne 0) { Fail 7 'alembic upgrade head failed (see the message above).' }
        } finally { Pop-Location }
        Done 'at head'
    }
}

if (Run 8) {
    Header 8 'Seed: platform configuration and the catalog'
    NeedVenv 8
    if ((Gate 8) -eq 10) {
        Done 'nothing to do: the database is at this version'
    } else {
        Push-Location $backend
        try {
            & $venvPython -m app.seed
            if ($LASTEXITCODE -ne 0) { Fail 8 'python -m app.seed failed (see the message above).' }
            # Rows written before other tech stacks have none: mark them .NET. Only NULL rows change.
            & $venvPython -m app.techstacks.assign_legacy
            if ($LASTEXITCODE -ne 0) { Fail 8 'python -m app.techstacks.assign_legacy failed (see the message above).' }
            # The database is at this version now: every developer pulls it and restarts.
            & $venvPython -m app.platform_version record
            if ($LASTEXITCODE -ne 0) { Fail 8 'python -m app.platform_version record failed (see the message above).' }
        } finally { Pop-Location }
        Done 'seeded'
    }
}

Write-Host ''
if ($Stage -ne 0) {
    Write-Host "Stage $Stage complete ($([int]((Get-Date) - $started).TotalSeconds) s)." -ForegroundColor Green
    exit 0
}
Write-Host "Bootstrap complete ($([int]((Get-Date) - $started).TotalSeconds) s)." -ForegroundColor Green
Write-Host 'Start the backend from its own terminal:'
Write-Host "  cd $backend; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $(if (EnvValue 'API_PORT') { EnvValue 'API_PORT' } else { '8001' })"
Write-Host 'and the frontend from another:'
Write-Host "  cd $frontend; npm run dev -- --port 5174 --strictPort"
