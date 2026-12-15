#!/usr/bin/env bash
set -euo pipefail

image=${1:?Provide the Docker image to test}
docker run --rm "$image" python -c 'import cv2, mediapipe, fastapi, uvicorn'
container=$(docker run --detach --publish 127.0.0.1::8000 "$image")
cleanup() {
    docker logs "$container" || true
    docker rm --force "$container" >/dev/null
}
trap cleanup EXIT

address=$(docker port "$container" 8000/tcp)
response=$(curl --fail --silent --show-error --noproxy '*' --max-time 5 \
    --retry 15 --retry-delay 1 --retry-all-errors "http://$address/health")
printf '%s\n' "$response"
[[ "$response" == '{"status":"ok"}' ]]
