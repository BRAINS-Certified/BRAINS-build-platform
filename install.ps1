# install.ps1 - install BRAINS Build Platform into ~/.claude/ (Windows).
# Run from the repository root. On Linux, macOS or WSL use ./install.sh.
#
#   .\install.ps1
#
# THIS SCRIPT RUNS PIP. Python dependencies that are missing or older than the
# minimum in pyproject.toml (filelock below 4.3.0 is one) are installed or
# upgraded in the Python named by $env:PYTHON (default: python), at the versions
# reviewed in requirements.txt (pip -c). Set BBP_NO_PIP=1 to be told what to do
# instead, with nothing installed.
#
# Optional environment: PYTHON, CLAUDE_HOME (default ~\.claude), BBP_BIN_DIR
# (default ~\.local\bin), BBP_NO_PIP.

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$HomeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
$ClaudeHome = if ($env:CLAUDE_HOME) { $env:CLAUDE_HOME } else { Join-Path $HomeDir ".claude" }
$SkillsTarget = Join-Path $ClaudeHome "skills"
$AgentsTarget = Join-Path (Join-Path $ClaudeHome "agents") "build"
$BinDir = if ($env:BBP_BIN_DIR) { $env:BBP_BIN_DIR } else { Join-Path (Join-Path $HomeDir ".local") "bin" }
$Python = if ($env:PYTHON) { $env:PYTHON } else { "python" }
$Checker = Join-Path (Join-Path $Here "scripts") "check_requirements.py"
$Pyproject = Join-Path $Here "pyproject.toml"
$Constraints = Join-Path $Here "requirements.txt"

function Stop-Install([string]$Message) {
    [Console]::Error.WriteLine($Message)
    exit 1
}

# Runs the version check. Returns the list of missing or too old requirements.
function Get-StaleRequirements {
    $out = & $Python $Checker $Pyproject
    $code = $LASTEXITCODE
    if ($code -eq 3) {
        Stop-Install "Stopped: a dependency line in $Pyproject could not be read (see above)."
    }
    if ($code -eq 4) {
        Stop-Install "Stopped: $Pyproject itself could not be read (see above)."
    }
    if ($code -ne 0) {
        Stop-Install ("Could not check the dependency minimums in $Pyproject with $Python.`n" +
            "Python 3.11 or newer is needed (set `$env:PYTHON to its path).")
    }
    return @($out | Where-Object { $_ -and $_.Trim() } | ForEach-Object { $_.Trim() })
}

Write-Output "Installing BRAINS Build Platform..."

# 1. Dependencies: importable is not enough, the version must meet pyproject.toml.
# Windows PowerShell 5.1 turns native stderr into a terminating error under "Stop"
# when it is redirected, so these two quiet calls run with "Continue".
$ErrorActionPreference = "Continue"
$used = & $Python -c "import sys; print(sys.executable, '(' + sys.version.split()[0] + ')')" 2>$null
$usedCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($usedCode -ne 0) { Stop-Install "Could not start Python as '$Python'. Set `$env:PYTHON to a Python 3.11 or newer." }
Write-Output "Python used for the dependencies: $used"

$stale = Get-StaleRequirements
if ($stale.Count -gt 0) {
    Write-Output "Dependencies missing or older than pyproject.toml allows:"
    $stale | ForEach-Object { Write-Output "  $_" }
    if ($env:BBP_NO_PIP -eq "1") {
        $quoted = ($stale | ForEach-Object { "'$_'" }) -join " "
        [Console]::Error.WriteLine("BBP_NO_PIP=1: nothing was installed. Install them, for example:")
        [Console]::Error.WriteLine("  $Python -m pip install --upgrade -c $Constraints $quoted")
        [Console]::Error.WriteLine("or create a virtual environment and set `$env:PYTHON to its python.")
        exit 1
    }
    if (-not (Test-Path $Constraints)) {
        Stop-Install "requirements.txt is missing, so the reviewed versions cannot be used. Stopping."
    }
    $quotedRun = ($stale | ForEach-Object { "'$_'" }) -join " "
    Write-Output "Running pip: $Python -m pip install --upgrade -c $Constraints $quotedRun"
    $pipArgs = @("-m", "pip", "install", "--upgrade", "-c", $Constraints) + $stale
    & $Python @pipArgs
    if ($LASTEXITCODE -ne 0) {
        Stop-Install ("pip could not install them.`n" +
            "Install them yourself, or create a virtual environment and set `$env:PYTHON to its python.")
    }
    if ((Get-StaleRequirements).Count -gt 0) {
        Stop-Install "pip ran but the versions above are still not met (is PYTHON a different interpreter from pip's?)."
    }
}
$ErrorActionPreference = "Continue"
& $Python -c "import pydantic, ruamel.yaml, jinja2, httpx, click, rich, filelock" 2>$null
$importCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($importCode -ne 0) {
    Stop-Install "Missing Python dependencies. Install them with: $Python -m pip install -c $Constraints pydantic ruamel.yaml jinja2 httpx click rich 'filelock>=4.3.0'"
}

# 2. Copy skills
if (-not (Test-Path $SkillsTarget)) { New-Item -ItemType Directory -Path $SkillsTarget -Force | Out-Null }
Get-ChildItem -Directory (Join-Path $Here "skills") | ForEach-Object {
    $dest = Join-Path $SkillsTarget $_.Name
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Copy-Item -Recurse $_.FullName $dest
    Write-Output "  installed skill: $($_.Name)"
}

# 3. Copy agents
if (-not (Test-Path $AgentsTarget)) { New-Item -ItemType Directory -Path $AgentsTarget -Force | Out-Null }
Get-ChildItem -File (Join-Path (Join-Path $Here "agents") "*.md") | ForEach-Object {
    $dest = Join-Path $AgentsTarget $_.Name
    Copy-Item -Force $_.FullName $dest
    Write-Output "  installed agent: $($_.Name)"
}

# 4. The bbp launcher: runs the chosen Python on this checkout's src folder.
if (-not (Test-Path $BinDir)) { New-Item -ItemType Directory -Path $BinDir -Force | Out-Null }
$PythonPath = (& $Python -c "import sys; print(sys.executable)").Trim()
$Src = Join-Path $Here "src"
# `if defined PYTHONPATH` avoids leaving a trailing `;` (an empty PYTHONPATH
# entry, which Python reads as "add the current directory") when the launcher
# runs in a shell where PYTHONPATH was never set.
$Launcher = "@echo off`r`n" +
    "if defined PYTHONPATH (set `"PYTHONPATH=$Src;%PYTHONPATH%`") else (set `"PYTHONPATH=$Src`")`r`n" +
    "set `"PYTHONSAFEPATH=1`"`r`n" +
    "`"$PythonPath`" -m build_platform.cli.main %*"
$Launcher | Set-Content -Encoding ascii (Join-Path $BinDir "bbp.cmd")
Write-Output "  installed launcher: $(Join-Path $BinDir 'bbp.cmd') (add this folder to PATH if it is not there)"

Write-Output ""
Write-Output "Done. Next: open Claude Code in a project folder and run /build-init."
