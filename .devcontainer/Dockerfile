FROM ghcr.io/astral-sh/uv:latest AS uv-bin
FROM python:3.13-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/home/vscode/.venvs/backend

COPY --from=uv-bin /uv /uvx /usr/local/bin/

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    gh \
    openssh-client \
    ca-certificates \
    curl \
    wget \
    jq \
    httpie \
    ripgrep \
    fd-find \
    tree \
    less \
    vim-tiny \
    make \
    procps \
    htop \
    iproute2 \
    iputils-ping \
    netcat-openbsd \
    ffmpeg \
    v4l-utils \
    libgl1 \
    libegl1 \
    libglib2.0-0 \
    libgomp1 \
    libportaudio2 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/bin/fdfind /usr/local/bin/fd \
    && groupadd --gid 1000 vscode \
    && useradd --uid 1000 --gid vscode \
       --create-home --shell /bin/bash vscode \
    && install -d -o vscode -g vscode /home/vscode/.venvs

USER vscode