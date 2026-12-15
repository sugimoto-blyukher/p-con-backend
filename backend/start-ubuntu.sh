#!/usr/bin/env bash
# Run after setup: bash backend/start-ubuntu.sh

set -eu

CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# The Ubuntu setup can install uv here without changing shell profiles.
uv_path=$(type -P uv) || uv_path="$HOME/.local/bin/uv"
if [[ ! -x "$uv_path" ]]; then
    printf '%s\n' 'uv was not found. Run setup-ubuntu.sh first.' >&2
    exit 1
fi

exec "$uv_path" run --locked python -m app.main
