<#
.SYNOPSIS
  Builds the release package: dist\mastercam-mcp-<version>.zip (+ .sha256).

.DESCRIPTION
  The zip holds the prebuilt add-in (addin\), the Python wheel, install.ps1 (one-step install, no .NET SDK),
  scripts\install-plugin.ps1, README.md, TESTING.md and FEATURES.md. Needs the .NET 10 SDK and Python with pip.
#>
[CmdletBinding()]
param(
    [string]$MastercamDir = "C:\Program Files\mcam",
    [string]$Python = "python"
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    $ver = (& $Python -c "import mastercam_mcp; print(mastercam_mcp.__version__)").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Could not read the package version" }
    $name = "mastercam-mcp-$ver"
    $dist = Join-Path $repo 'dist'
    $stage = Join-Path $dist $name
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force (Join-Path $stage 'addin'), (Join-Path $stage 'scripts') | Out-Null

    # The lathe bridge (C++/CLI over the Mastercam C++ SDK): a release ships it, so the SDK and C++ tools with MFC are required.
    Write-Host "Building the lathe bridge ..."
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $msbuild = if (Test-Path $vswhere) { & $vswhere -latest -requires Microsoft.VisualStudio.Component.VC.ATLMFC -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1 }
    if (-not $msbuild -or -not (Test-Path (Join-Path $MastercamDir 'sdk'))) { throw "The lathe bridge needs the Mastercam SDK ($MastercamDir\sdk) and the C++ build tools with MFC" }
    & $msbuild plugin\McamMcp.Lathe\McamMcp.Lathe.vcxproj -p:Configuration=Release -p:Platform=x64 "-p:MastercamDir=$MastercamDir" -v:m -nologo
    if ($LASTEXITCODE -ne 0) { throw "Lathe bridge build failed" }

    Write-Host "Building the add-in ..."
    dotnet build plugin\McamMcp -c Release -nologo -v q -p:MastercamDir="$MastercamDir"
    if ($LASTEXITCODE -ne 0) { throw "Add-in build failed" }
    foreach ($f in 'McamMcp.dll', 'McamMcp.ft', 'McamMcp.pdb', 'McamMcp.Lathe.dll', 'Ijwhost.dll') { Copy-Item (Join-Path 'plugin\McamMcp\bin\Release' $f) (Join-Path $stage 'addin') }

    Write-Host "Building the wheel ..."
    if (Test-Path build) { Remove-Item build -Recurse -Force }   # stale build\lib files would end up in the wheel
    & $Python -m pip wheel --no-deps -q --disable-pip-version-check -w $stage .
    if (-not (Get-ChildItem $stage -Filter 'mastercam_mcp-*.whl')) { throw "Wheel build failed" }

    Copy-Item scripts\release\install.ps1 $stage
    Copy-Item scripts\install-plugin.ps1 (Join-Path $stage 'scripts')
    Copy-Item README.md, docs\TESTING.md, docs\FEATURES.md $stage

    $zip = Join-Path $dist "$name.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip
    $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
    # LF only: sha256sum -c reads a trailing CR as part of the file name.
    [IO.File]::WriteAllText("$zip.sha256", "$hash  $name.zip`n", [Text.Encoding]::ASCII)
    Write-Host "Release: $zip"
    Write-Host "SHA256:  $hash"
} finally { Pop-Location }
