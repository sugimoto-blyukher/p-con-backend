#Requires -Version 5.1
# Run after setup: .\backend\start-windows.ps1

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$originalPath = $env:Path
Push-Location -LiteralPath $PSScriptRoot
try {
    $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $uv) {
        # WinGet can update the registered PATH after this shell was opened.
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $env:Path = "$originalPath;$userPath;$machinePath"
        $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $uv) {
            throw 'uv.exe was not found. Run setup-windows.ps1 first.'
        }
    }

    & $uv.Source run --locked python -m app.main
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
    $env:Path = $originalPath
}

exit $exitCode
