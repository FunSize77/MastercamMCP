<#
.SYNOPSIS
  One-step install of the Mastercam MCP release package (no .NET SDK needed).

.DESCRIPTION
  1. Installs the Python package (the MCP server) from the wheel in this folder, with its dependencies from PyPI.
  2. Copies the prebuilt Mastercam add-in (addin\McamMcp.dll, McamMcp.ft) into Mastercam's chooks folder.
     That needs administrator rights: run from an elevated PowerShell or approve the UAC prompt.
  3. Optionally sets the add-in to load whenever Mastercam starts (-Startup) and registers the server with your MCP
     clients (-Client claude-desktop,claude-code,cursor,vscode,windsurf,codex,gemini,lmstudio). Each client file is
     backed up first. Any other client: python -m mastercam_mcp --print-config prints the block to paste.

  Close Mastercam first. Nothing in your Mastercam files is changed; -Startup edits one line of mcamx.config
  (a backup is written next to it).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Startup -Client cursor,vscode
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$MastercamDir = "C:\Program Files\mcam",
    [string]$Python = "python",
    [switch]$Startup,
    [string[]]$Client,     # claude-desktop, claude-code, cursor, vscode, windsurf, codex, gemini, lmstudio
    [string]$Tools,        # tool profile for those clients, e.g. core (see README)
    [switch]$ClaudeDesktop,
    [switch]$ClaudeCode,
    [switch]$SkipPython,
    [switch]$SkipAddin,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$plugin = Join-Path $here 'scripts\install-plugin.ps1'

function Invoke-Python([string[]]$a) {
    & $Python @a
    if ($LASTEXITCODE -ne 0) { throw "$Python $($a -join ' ') failed (exit $LASTEXITCODE)" }
}

if ($Uninstall) {
    if (-not $SkipAddin) { & $plugin -Uninstall -MastercamDir $MastercamDir }
    if (-not $SkipPython) { & $Python -m pip uninstall -y mastercam-mcp }
    Write-Host "Uninstalled. Remove the 'mastercam' entry from your MCP client's configuration if you added one."
    return
}

if (-not $SkipPython) {
    $v = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $v) { throw "Python not found ('$Python'). Install Python 3.10+ from python.org, or pass -Python <path to python.exe>." }
    if ([version]$v -lt [version]'3.10') { throw "Python $v found; 3.10 or newer is needed." }
    $wheel = Get-ChildItem $here -Filter 'mastercam_mcp-*.whl' | Select-Object -First 1
    if (-not $wheel) { throw "No mastercam_mcp-*.whl next to install.ps1" }
    Write-Host "Installing the MCP server ($($wheel.Name)) into Python $v ..."
    Invoke-Python @('-m', 'pip', 'install', '--upgrade', '--force-reinstall', '--no-deps', $wheel.FullName)
    Invoke-Python @('-m', 'pip', 'install', $wheel.FullName)
}

if (-not $SkipAddin) {
    if (Get-Process Mastercam -ErrorAction SilentlyContinue) { throw "Mastercam is running. Close it, then run install.ps1 again." }
    if (-not (Test-Path (Join-Path $MastercamDir 'Mastercam.exe'))) { throw "Mastercam.exe not found in $MastercamDir. Pass -MastercamDir <folder>." }
    $args2 = @{ AddinDir = (Join-Path $here 'addin'); MastercamDir = $MastercamDir }
    if ($Startup) { $args2.Startup = $true }
    & $plugin @args2
}

$exe = (& $Python -c "import sys; print(sys.executable)").Trim()

$names = @($Client | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })
if ($ClaudeDesktop) { $names += 'claude-desktop' }
if ($ClaudeCode) { $names += 'claude-code' }
$names = @($names | Select-Object -Unique)
if ($names.Count -gt 0) {
    $cfgArgs = @('-m', 'mastercam_mcp', '--configure', ($names -join ','))
    if ($Tools) { $cfgArgs += @('--tools', $Tools) }
    & $Python @cfgArgs
    if ($LASTEXITCODE -ne 0) { Write-Warning "Some clients were not configured (see above). python -m mastercam_mcp --print-config <client> prints the block to paste." }
}

Write-Host ""
Write-Host "Installed. Next:"
Write-Host "  1. Start Mastercam 2027. Without -Startup, load the bridge from Add-Ins > MCP Bridge."
Write-Host "  2. Check:  & `"$exe`" -m mastercam_mcp --check"
if ($names.Count -eq 0) {
    Write-Host "  3. Add the server to your MCP client: rerun with -Client <name> (claude-desktop, claude-code, cursor, vscode,"
    Write-Host "     windsurf, codex, gemini, lmstudio), or print the block to paste:  & `"$exe`" -m mastercam_mcp --print-config"
    Write-Host "     See TESTING.md."
}
