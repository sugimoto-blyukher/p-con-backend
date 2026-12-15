#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../backend"

if [[ ! -f pyproject.toml || ! -f uv.lock ]]; then
    echo "pyproject.toml and uv.lock are required." >&2
    exit 1
fi

uv sync --locked --python /usr/local/bin/python3.13

uv pip check

uv run --locked python - <<'PY'
import sys
import cv2
import mediapipe
import fastapi

assert sys.version_info[:2] == (3, 13)

print("Development environment initialized.")
print("Python:", sys.version.split()[0])
print("OpenCV:", cv2.__version__)
print("MediaPipe:", mediapipe.__version__)
print("FastAPI:", fastapi.__version__)
PY