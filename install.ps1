# install.ps1 — install BRAINS Build Platform into ~/.claude/ (Windows).
# Run from the repository root. On Linux, macOS or WSL use ./install.sh.

$ErrorActionPreference = "Stop"

$ClaudeHome = "$env:USERPROFILE\.claude"
$SkillsTarget = "$ClaudeHome\skills"
$AgentsTarget = "$ClaudeHome\agents\build"

Write-Output "Installing BRAINS Build Platform..."

# 1. Verify the Python package is installed editable (or install it now)
$pkg = pip show build-platform 2>$null
if (-not $pkg) {
    Write-Output "Installing build_platform Python package (editable)..."
    pip install -e ".[dev]"
}

# 2. Copy skills
if (-not (Test-Path $SkillsTarget)) { New-Item -ItemType Directory -Path $SkillsTarget -Force | Out-Null }
Get-ChildItem -Directory .\skills | ForEach-Object {
    $dest = Join-Path $SkillsTarget $_.Name
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Copy-Item -Recurse $_.FullName $dest
    Write-Output "  installed skill: $($_.Name)"
}

# 3. Copy agents
if (-not (Test-Path $AgentsTarget)) { New-Item -ItemType Directory -Path $AgentsTarget -Force | Out-Null }
Get-ChildItem -File .\agents\*.md | ForEach-Object {
    $dest = Join-Path $AgentsTarget $_.Name
    Copy-Item -Force $_.FullName $dest
    Write-Output "  installed agent: $($_.Name)"
}

# 4. The bbp launcher
$BinDir = "$env:USERPROFILE\.local\bin"
if (-not (Test-Path $BinDir)) { New-Item -ItemType Directory -Path $BinDir -Force | Out-Null }
"@echo off`r`npython -m build_platform.cli.main %*" | Set-Content -Encoding ascii (Join-Path $BinDir "bbp.cmd")
Write-Output "  installed launcher: $BinDir\bbp.cmd (add this folder to PATH if it is not there)"

Write-Output ""
Write-Output "Done. Next: open Claude Code in a project folder and run /build-init."
