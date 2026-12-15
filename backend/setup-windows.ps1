#Requires -Version 5.1
# Run as the user who will start the backend: .\backend\setup-windows.ps1

$ErrorActionPreference = 'Stop'
# Inspect native exit codes explicitly, including WinGet's already-installed result.
$PSNativeCommandUseErrorActionPreference = $false

function Install-WinGetPackage {
    param([string]$PackageId)

    Write-Host "Installing $PackageId..."
    & winget.exe install --id $PackageId --exact --source winget --no-upgrade `
        --accept-source-agreements --accept-package-agreements
    $exitCode = $LASTEXITCODE
    # 0x8A15002B means WinGet found no applicable update.
    if ($exitCode -ne 0 -and $exitCode -ne -1978335189) {
        throw "WinGet failed to install $PackageId (exit $exitCode)."
    }
}

if ($env:OS -ne 'Windows_NT' -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Run this script from 64-bit PowerShell on x64 Windows.'
}
if (-not (Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'WinGet is required. Install or update App Installer and run setup again.'
}

Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($file in @('.python-version', 'pyproject.toml', 'uv.lock')) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "Missing $file. Run this script from a complete backend checkout."
        }
    }

    # The Windows sounddevice wheel includes PortAudio.
    Install-WinGetPackage 'Microsoft.VCRedist.2015+.x64'

    $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $uv) {
        Install-WinGetPackage 'astral-sh.uv'
        # WinGet updates the registered PATH, which the current process has not picked up.
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $env:Path = "$env:Path;$userPath;$machinePath"
        $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $uv) {
            throw 'uv.exe is unavailable after installation. Open a new PowerShell window and run setup again.'
        }
    }

    Write-Host 'Synchronizing Python dependencies...'
    & $uv.Source sync --locked
    if ($LASTEXITCODE -ne 0) {
        throw "Python dependency synchronization failed (exit $LASTEXITCODE)."
    }

    @'
from pathlib import Path

from faster_whisper.utils import download_model
from huggingface_hub import hf_hub_download

from audio.config import AsrConfig
from audio.diarizer import DEFAULT_SPEAKER_FILENAME, DEFAULT_SPEAKER_REPO

print("Preparing Faster Whisper Small...")
whisper_dir = Path(download_model(AsrConfig().model))
for filename in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
    if not (whisper_dir / filename).is_file():
        raise FileNotFoundError(f"Faster Whisper cache is missing {filename}.")
print("Preparing WeSpeaker...")
hf_hub_download(repo_id=DEFAULT_SPEAKER_REPO, filename=DEFAULT_SPEAKER_FILENAME)
'@ | & $uv.Source run --locked --no-sync python -B -u -
    if ($LASTEXITCODE -ne 0) {
        throw "Speech model preparation failed (exit $LASTEXITCODE)."
    }

    Write-Host 'Setup complete. From the backend directory, run:'
    Write-Host '  uv run --locked python -m app.main'
} finally {
    Pop-Location
}
