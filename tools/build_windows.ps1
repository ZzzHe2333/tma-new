param([string]$DistPath = 'dist',[string]$SigningConfig = '',[switch]$RequireSignature,[switch]$LocalTestSigning,[switch]$SkipLegacyScripts)
$ErrorActionPreference = 'Stop'
$projectPath = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'windows_signing.ps1')
if ($LocalTestSigning) {
    if ($RequireSignature) { throw 'LocalTestSigning cannot satisfy the public release RequireSignature policy.' }
    . (Join-Path $PSScriptRoot '..\local-admin\private-reference\tools\local_windows_signing.ps1')
    if (-not $SigningConfig) { $SigningConfig = Get-TmaLocalSigningConfigPath }
    Get-TmaLocalSigningPlan $SigningConfig | Out-Null
} else {
    if (-not $SigningConfig) { $SigningConfig = Get-TmaSigningConfigPath }
    Initialize-TmaSigningConfig $SigningConfig | Out-Null
    $signingPlan = Get-TmaSigningPlan (Read-TmaSigningConfig $SigningConfig) -RequireSignature:$RequireSignature
    if (-not $signingPlan.Enabled -and -not $signingPlan.Tool) { throw 'Windows SDK SignTool is required for self-signing.' }
}
$distributionPath = if ([IO.Path]::IsPathRooted($DistPath)) { $DistPath } else { Join-Path $projectPath $DistPath }
$packagePath = Join-Path $distributionPath 'ZzzHe TMA Analysis'
$pythonExecutable = (Get-Command python.exe).Source
$buildOriginalPath = $env:PATH
$pythonDirectory = Split-Path -Parent $pythonExecutable
# Dependency discovery must not pick unrelated ICU/API DLLs from tools such as
# Poppler on the calling shell PATH. This affects this build process only.
$env:PATH = @($pythonDirectory, (Join-Path $pythonDirectory 'Scripts'), (Join-Path $env:SystemRoot 'System32'), $env:SystemRoot) -join ';'
Push-Location -LiteralPath $projectPath
try {
    & $pythonExecutable -m PyInstaller --noconfirm --clean --distpath $distributionPath 'ZzzHe TMA Analysis.spec'
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
    & $pythonExecutable (Join-Path $projectPath 'tools\verify_execution_manifest.py') (Join-Path $packagePath 'ZzzHe TMA Analysis.exe')
    if ($LASTEXITCODE -ne 0) { throw 'Executable administrator manifest verification failed' }
    Copy-Item -LiteralPath (Join-Path $projectPath 'README.md') -Destination (Join-Path $packagePath 'README.md')
    Copy-Item -LiteralPath (Join-Path $projectPath 'tools\diagnostic_start.cmd') -Destination (Join-Path $packagePath 'diagnostic_start.cmd')
    $docsDestination = Join-Path $packagePath 'docs'
    New-Item -ItemType Directory -Force -Path $docsDestination | Out-Null
    $screenshots = Join-Path $docsDestination 'screenshots'
    New-Item -ItemType Directory -Force -Path $screenshots | Out-Null
    foreach ($image in 'overlay.png', 'measurement.png', 'welcome.png') {
        Copy-Item -LiteralPath (Join-Path $projectPath "docs/screenshots/$image") -Destination $screenshots -ErrorAction Stop
    }
    $appVersion = & $pythonExecutable -c 'from tma_app import __version__; print(__version__)'
    if ($LASTEXITCODE -ne 0) { throw 'Failed to read release version' }
    $releaseNotes = Join-Path $projectPath "docs\release-$appVersion.md"
    if (Test-Path -LiteralPath $releaseNotes -PathType Leaf) {
        Copy-Item -LiteralPath $releaseNotes -Destination $docsDestination
        Copy-Item -LiteralPath $releaseNotes -Destination (Join-Path $packagePath 'RELEASE_NOTES.md')
    }
    & $pythonExecutable -c 'import sys; from tools.build_t1_t2_h_standalone import build; build(sys.argv[1])' (Join-Path $packagePath 'T1-T2-H\extract_t1_t2_h.py')
    if ($LASTEXITCODE -ne 0) { throw 'Standalone T1/T2/H script build failed' }
    # Signing is the final binary mutation. Hashes are generated afterwards.
    $env:PATH = $buildOriginalPath
    if ($LocalTestSigning) {
        Invoke-TmaLocalReleaseSigning -PackagePath $packagePath -ConfigPath $SigningConfig | ConvertTo-Json -Depth 4
    } elseif (-not $signingPlan.Enabled) {
        & $pythonExecutable -m tools.self_sign $signingPlan.Tool $packagePath
        if ($LASTEXITCODE -ne 0) { throw 'Self-signing failed. Do not publish this build.' }
    } else {
        Invoke-TmaReleaseSigning -PackagePath $packagePath -ConfigPath $SigningConfig -RequireSignature:$RequireSignature | ConvertTo-Json -Depth 4
    }
} finally {
    $env:PATH = $buildOriginalPath
    Pop-Location
}
