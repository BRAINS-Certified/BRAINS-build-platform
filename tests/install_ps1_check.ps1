# Check install.ps1 in a throwaway environment. Run by the "installer (windows)" CI job,
# and runnable anywhere PowerShell and Python 3.11+ are installed:
#
#   pwsh -NoProfile -File tests/install_ps1_check.ps1 -Shell pwsh
#
# Nothing outside a temporary folder is touched: the profile, the .claude folder and
# the launcher folder all point into it, and pip works in a fresh virtual environment.
param(
    [string]$Shell = "pwsh",
    [string]$BasePython = "python"
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("bbp-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Tmp | Out-Null
$failures = @()

function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Output "PASS $Name" } else { Write-Output "FAIL $Name"; $script:failures += $Name }
}

function New-Env([string]$Name) {
    $venv = Join-Path $Tmp "venv-$Name"
    & $BasePython -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "venv failed" }
    $py = if ($IsWindows -or $env:OS -eq "Windows_NT") { Join-Path $venv "Scripts\python.exe" } else { Join-Path $venv "bin/python" }
    & $py -m pip install --quiet -c (Join-Path $Repo "requirements.txt") pydantic ruamel.yaml jinja2 httpx click rich
    if ($LASTEXITCODE -ne 0) { throw "pip failed" }
    & $py -m pip install --quiet "filelock==3.20.0"
    if ($LASTEXITCODE -ne 0) { throw "pip failed" }
    return $py
}

function Get-FilelockVersion([string]$Py) {
    return (& $Py -c "import importlib.metadata as m; print(m.version('filelock'))").Trim()
}

function Invoke-Installer([string]$Py, [string]$Name, [string]$Root, [bool]$NoPip) {
    $home_ = Join-Path $Tmp "home-$Name"
    New-Item -ItemType Directory -Path $home_ -Force | Out-Null
    $env:USERPROFILE = $home_
    $env:HOME = $home_
    $env:CLAUDE_HOME = Join-Path $home_ ".claude"
    $env:BBP_BIN_DIR = Join-Path $home_ "bin"
    $env:PYTHON = $Py
    if ($NoPip) { $env:BBP_NO_PIP = "1" } else { Remove-Item Env:BBP_NO_PIP -ErrorAction SilentlyContinue }
    # Windows PowerShell 5.1 raises native stderr as an error under "Stop"; keep going.
    $ErrorActionPreference = "Continue"
    $out = & $Shell -NoProfile -File (Join-Path $Root "install.ps1") 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    return @{ Code = $code; Out = $out; Home = $home_ }
}

try {
    # 1. Old filelock, pip switched off: refuse, say why, change nothing.
    $py = New-Env "nopip"
    $r = Invoke-Installer $py "nopip" $Repo $true
    Check "BBP_NO_PIP: exits 1" ($r.Code -eq 1)
    Check "BBP_NO_PIP: names filelock>=" ($r.Out -match "filelock>=")
    Check "BBP_NO_PIP: says nothing was installed" ($r.Out -match "nothing was installed")
    Check "BBP_NO_PIP: filelock left as it was" ((Get-FilelockVersion $py) -eq "3.20.0")
    Check "BBP_NO_PIP: no launcher written" (-not (Test-Path (Join-Path $r.Home "bin\bbp.cmd")))
    Check "prints the Python it will change" ($r.Out -match "Python used for the dependencies")

    # 2. A requirement line it cannot read: stop.
    $mini = Join-Path $Tmp "mini"
    New-Item -ItemType Directory -Path $mini | Out-Null
    Copy-Item (Join-Path $Repo "install.ps1") $mini
    Copy-Item (Join-Path $Repo "requirements.txt") $mini
    Copy-Item -Recurse (Join-Path $Repo "scripts") $mini
    $text = (Get-Content (Join-Path $Repo "pyproject.toml") -Raw).Replace('"filelock>=4.3.0"', '"filelock>=4.3.0,<5"')
    [System.IO.File]::WriteAllText((Join-Path $mini "pyproject.toml"), $text)  # no byte-order mark
    $r = Invoke-Installer $py "bad" $mini $false
    Check "unreadable line: exits 1" ($r.Code -eq 1)
    Check "unreadable line: says which line" ($r.Out -match "Cannot read the requirement line")
    Check "unreadable line: filelock left as it was" ((Get-FilelockVersion $py) -eq "3.20.0")

    # 2b. pyproject.toml itself unreadable (no [project] dependencies at all): a
    # distinct message from "a dependency line could not be read" (R7).
    $nodeps = Join-Path $Tmp "nodeps"
    New-Item -ItemType Directory -Path $nodeps | Out-Null
    Copy-Item (Join-Path $Repo "install.ps1") $nodeps
    Copy-Item (Join-Path $Repo "requirements.txt") $nodeps
    Copy-Item -Recurse (Join-Path $Repo "scripts") $nodeps
    [System.IO.File]::WriteAllText((Join-Path $nodeps "pyproject.toml"), "[tool.other]`nx = 1`n")
    $r = Invoke-Installer $py "nodeps" $nodeps $false
    Check "unreadable pyproject: exits 1" ($r.Code -eq 1)
    Check "unreadable pyproject: says 'itself'" ($r.Out -match "itself could not be read")
    Check "unreadable pyproject: not the per-line message" ($r.Out -notmatch "a dependency line in")

    # 3. Old filelock, pip on: upgraded to the reviewed version; skills, agents, launcher written.
    $r = Invoke-Installer $py "pip" $Repo $false
    if ($r.Code -ne 0) { Write-Output $r.Out }
    Check "pip: exits 0" ($r.Code -eq 0)
    $v = Get-FilelockVersion $py
    Check "pip: filelock replaced (now $v)" ($v -ne "3.20.0" -and [version]($v -replace '[^0-9.].*$', '') -ge [version]"4.3.0")
    $launcherPath = Join-Path $r.Home "bin\bbp.cmd"
    Check "pip: launcher written" (Test-Path $launcherPath)
    Check "pip: skills installed" ((Get-ChildItem -Directory (Join-Path $r.Home ".claude\skills") -ErrorAction SilentlyContinue).Count -gt 0)
    $launcherText = Get-Content $launcherPath -Raw
    Check "launcher sets PYTHONSAFEPATH=1" ($launcherText -match "PYTHONSAFEPATH=1")
    Check "launcher does not leave a trailing empty PYTHONPATH entry" ($launcherText -match "if defined PYTHONPATH")

    # 4. Up to date: no pip run.
    $r = Invoke-Installer $py "again" $Repo $true
    Check "up to date: exits 0 even with BBP_NO_PIP" ($r.Code -eq 0)
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

if ($failures.Count -gt 0) {
    Write-Output ("FAILED: " + ($failures -join "; "))
    exit 1
}
Write-Output "All install.ps1 checks passed."
