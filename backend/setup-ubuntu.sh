#!/usr/bin/env bash
# Run as the user who will start the backend: bash backend/setup-ubuntu.sh

set -euo pipefail

stage='checking the setup directory'
trap 'status=$?; printf "Setup failed while %s (exit %s).\n" "$stage" "$status" >&2; exit "$status"' ERR

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -f .python-version || ! -f pyproject.toml || ! -f uv.lock ]]; then
    printf '%s\n' 'Run this script from a complete backend checkout.' >&2
    exit 1
fi

stage='checking the operating system'
source /etc/os-release
if [[ ${ID:-} != ubuntu ]]; then
    printf '%s\n' 'This setup script requires Ubuntu.' >&2
    exit 1
fi

stage='installing Ubuntu packages'
echo 'Installing Ubuntu runtime packages...'
apt=(apt-get)
if (( EUID != 0 )); then
    apt=(sudo apt-get)
fi
"${apt[@]}" update

glib_package=libglib2.0-0
if apt-cache show --no-all-versions libglib2.0-0t64 >/dev/null 2>&1; then
    glib_package=libglib2.0-0t64
fi
"${apt[@]}" install -y --no-install-recommends \
    ca-certificates curl libportaudio2 libgl1 libegl1 "$glib_package" libgomp1

stage='installing uv'
if ! command -v uv >/dev/null; then
    export PATH="$PATH:$HOME/.local/bin"
    if ! command -v uv >/dev/null; then
        echo 'Installing uv...'
        curl --fail --silent --show-error --location https://astral.sh/uv/install.sh \
            | UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh
    fi
fi
uv_path=$(command -v uv)

stage='synchronizing Python dependencies'
echo 'Synchronizing Python dependencies...'
"$uv_path" sync --locked

stage='downloading speech models'
"$uv_path" run --locked --no-sync python -B -u - <<'PYTHON'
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
PYTHON

printf 'Setup complete. To start the backend, run these commands:\n'
printf '  cd %q\n  %q run --locked python -m app.main\n' "$PWD" "$uv_path"
