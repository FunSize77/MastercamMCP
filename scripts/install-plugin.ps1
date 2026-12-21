<#
.SYNOPSIS
  Builds and installs the Mastercam MCP Bridge NET-Hook into Mastercam 2027.

.DESCRIPTION
  * Builds plugin\McamMcp (Release) unless -NoBuild.
  * -AddinDir installs a prebuilt McamMcp.dll / McamMcp.ft from that folder (release package; implies -NoBuild).
  * Copies McamMcp.dll to <Mastercam>\chooks\McamMcp\ and McamMcp.ft to <Mastercam>\chooks\.
    Writing under Program Files needs an elevated shell; the script relaunches itself elevated if needed.
  * -Startup sets the bridge as Mastercam's startup add-in (Configuration > Start/Exit > Startup)
    in the user's mcamx.config so the pipe server is up whenever Mastercam starts. A backup of the
    config is written next to it first.
  * -StartupOnly only updates the startup setting (no build/copy).
  * Mastercam must be closed while installing (the DLL is locked while it runs).

.EXAMPLE
  .\scripts\install-plugin.ps1 -Startup
.EXAMPLE
  .\scripts\install-plugin.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$MastercamDir = "C:\Program Files\mcam",
    [string]$Config = "$env:USERPROFILE\Documents\My Mastercam 2027\Mastercam\CONFIG\mcamx.config",
    [switch]$Startup,
    [switch]$NoBuild,
    [string]$AddinDir,
    [switch]$Uninstall,
    [switch]$StartupOnly,
    [switch]$FilesOnly   # internal: the elevated uninstall child removes files and leaves the user's config alone
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$project = Join-Path $repo 'plugin\McamMcp'
$outDir = if ($AddinDir) { (Resolve-Path $AddinDir).Path } else { Join-Path $project 'bin\Release' }
if ($AddinDir) { $NoBuild = [switch]$true }
$hookDir = Join-Path $MastercamDir 'chooks\McamMcp'
$ftDest = Join-Path $MastercamDir 'chooks\McamMcp.ft'
$dllDest = Join-Path $hookDir 'McamMcp.dll'

function Test-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

# The elevated copy runs in the same PowerShell as this script: PowerShell 7 (pwsh) when started from it, Windows
# PowerShell 5.1 (powershell.exe, always present on Windows) otherwise.
$shellExe = if ($PSVersionTable.PSEdition -eq 'Core' -and (Get-Command pwsh -ErrorAction SilentlyContinue)) { 'pwsh.exe' } else { 'powershell.exe' }

function Join-Args([string[]]$items) {
    # Start-Process joins -ArgumentList with spaces and does not quote, so quote anything with a space.
    ($items | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -join ' '
}

function Set-StartupAddin([string]$value) {
    if (-not (Test-Path $Config)) { Write-Warning "Config not found: $Config (start Mastercam once, then rerun with -Startup)"; return }
    $text = [IO.File]::ReadAllText($Config)
    $pattern = '(?m)^(\s*16010\.\s*Startup\?\s*)(.*?)\s*$'
    if ($text -notmatch $pattern) { Write-Warning "Could not find the 'Startup?' setting in $Config; set it in Mastercam: File > Configuration > Start/Exit > Startup."; return }
    $backup = "$Config.bak-$(Get-Date -Format yyyyMMddHHmmss)"
    Copy-Item $Config $backup
    $new = [regex]::Replace($text, $pattern, { param($m) $m.Groups[1].Value + $value })
    [IO.File]::WriteAllText($Config, $new, (New-Object Text.UTF8Encoding($true)))
    Write-Host "Startup add-in set to '$value' (backup: $backup)"
}

if ($StartupOnly) { Set-StartupAddin $dllDest; return }

if (Get-Process Mastercam -ErrorAction SilentlyContinue) {
    throw "Mastercam is running. Close it before installing or uninstalling the bridge."
}

if ($Uninstall) {
    if (-not (Test-Admin)) {
        Start-Process $shellExe -Verb RunAs -Wait -ArgumentList (Join-Args @('-NoProfile','-ExecutionPolicy','Bypass','-File', $PSCommandPath, '-Uninstall', '-FilesOnly', '-MastercamDir', $MastercamDir))
    } else {
        Remove-Item $ftDest -ErrorAction SilentlyContinue
        Remove-Item $hookDir -Recurse -ErrorAction SilentlyContinue
        Write-Host "Removed the bridge from $MastercamDir"
    }
    if ($FilesOnly) { return }
    if ((Test-Path $dllDest) -or (Test-Path $ftDest)) { throw "Uninstall did not remove $hookDir (was the UAC prompt declined?)" }
    $cfg = if (Test-Path $Config) { [IO.File]::ReadAllText($Config) } else { '' }
    if ($cfg -match '(?m)^\s*16010\.\s*Startup\?\s*.*McamMcp') { Set-StartupAddin 'None' }
    return
}

if (-not $NoBuild) {
    # The lathe bridge (C++/CLI over the Mastercam C++ SDK) is optional: it needs the SDK and the C++ build tools with
    # MFC. Without it the add-in still builds, and its lathe commands answer LatheNotInstalled.
    $sdkDir = Join-Path $MastercamDir 'sdk'
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $msbuild = if (Test-Path $vswhere) { & $vswhere -latest -requires Microsoft.VisualStudio.Component.VC.ATLMFC -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1 }
    if ((Test-Path $sdkDir) -and $msbuild) {
        Write-Host "Building the lathe bridge ..."
        & $msbuild (Join-Path $repo 'plugin\McamMcp.Lathe\McamMcp.Lathe.vcxproj') -p:Configuration=Release -p:Platform=x64 "-p:MastercamDir=$MastercamDir" -v:m -nologo
        if ($LASTEXITCODE -ne 0) { throw "Lathe bridge build failed" }
    } else {
        Write-Warning "Lathe support skipped: Mastercam SDK not found ($sdkDir) or no C++ build tools with MFC."
    }
    Write-Host "Building $project ..."
    dotnet build $project -c Release -nologo -v q -p:MastercamDir="$MastercamDir"
    if ($LASTEXITCODE -ne 0) { throw "Build failed" }
}
foreach ($f in 'McamMcp.dll', 'McamMcp.ft') {
    if (-not (Test-Path (Join-Path $outDir $f))) { throw "Missing build output: $(Join-Path $outDir $f)" }
}

if (Test-Admin) {
    New-Item -ItemType Directory -Force $hookDir | Out-Null
    Copy-Item (Join-Path $outDir 'McamMcp.dll') $hookDir -Force
    Copy-Item (Join-Path $outDir 'McamMcp.pdb') $hookDir -Force -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $outDir 'McamMcp.ft') $ftDest -Force
    # The lathe bridge and the C++/CLI host shim it needs, when the add-in was built with them; otherwise remove any
    # left from an earlier install, so the add-in matches its build.
    foreach ($f in 'McamMcp.Lathe.dll', 'Ijwhost.dll') {
        $src = Join-Path $outDir $f
        if (Test-Path $src) { Copy-Item $src $hookDir -Force; Write-Host "Installed: $(Join-Path $hookDir $f)" }
        else { Remove-Item (Join-Path $hookDir $f) -ErrorAction SilentlyContinue }
    }
    Write-Host "Installed: $dllDest"
    Write-Host "Installed: $ftDest"
} else {
    Write-Host "Copying into $MastercamDir needs administrator rights; approve the UAC prompt..."
    $p = Start-Process $shellExe -Verb RunAs -Wait -PassThru -ArgumentList (Join-Args @('-NoProfile','-ExecutionPolicy','Bypass','-File', $PSCommandPath, '-NoBuild', '-AddinDir', $outDir, '-MastercamDir', $MastercamDir))
    $built = (Get-FileHash (Join-Path $outDir 'McamMcp.dll')).Hash
    $installed = if (Test-Path $dllDest) { (Get-FileHash $dllDest).Hash } else { '' }
    if ($p.ExitCode -ne 0 -or $built -ne $installed) {
        throw "Elevated copy failed (exit $($p.ExitCode)): $dllDest does not match the new build. Run this script from an elevated PowerShell instead."
    }
}

if ($Startup) {
    # The user config is per-user: never touch it from the elevated (possibly different-user) process.
    Set-StartupAddin $dllDest
}

Write-Host ""
Write-Host "Done. Start Mastercam; the bridge listens on \\.\pipe\mastercam_mcp."
if (-not $Startup) { Write-Host "Load it with Add-Ins > 'MCP Bridge' (or rerun with -Startup to load it automatically)." }
Write-Host "Check from a shell:  python -m mastercam_mcp --check"
