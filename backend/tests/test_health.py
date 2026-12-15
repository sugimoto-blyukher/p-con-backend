import asyncio
import logging
from pathlib import Path

import httpx
import pytest

from app.main import create_app
from audio import service
from audio.config import AudioConfig
from audio.service import AudioService


def test_health_without_devices(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    default_config_path: Path,
) -> None:
    def unexpected(_config: AudioConfig) -> AudioService:
        pytest.fail("Default configuration must skip audio initialization")

    monkeypatch.setattr(service, "AudioService", unexpected)
    caplog.set_level(logging.INFO)
    application = create_app(default_config_path)
    assert application.state.hat_store.list_all() == []

    async def check_health() -> None:
        async with (
            application.router.lifespan_context(application),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://testserver",
            ) as client,
        ):
            response = await client.get("/health")
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/json"
            assert response.json() == {"status": "ok"}
            assert (await client.get("/missing")).status_code == 404

    asyncio.run(check_health())
    assert caplog.messages.count("Application started") == 1
    assert caplog.messages.count("Application stopped") == 1


def test_documentation() -> None:
    async def check_documentation() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()),
            base_url="http://testserver",
        ) as client:
            assert (await client.get("/docs")).status_code == 200
            assert (await client.get("/redoc")).status_code == 200
            assert set((await client.get("/openapi.json")).json()["paths"]) == {
                "/health",
                "/audio/status",
                "/audio/latest",
            }

    asyncio.run(check_documentation())


def test_configured_logging_level(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, default_config_path: Path
) -> None:
    path = tmp_path / "quiet.toml"
    path.write_text('[logging]\nlevel = "WARNING"\n', encoding="utf-8")
    caplog.set_level(logging.DEBUG)

    async def run_lifespan(config_path: Path) -> None:
        application = create_app(config_path)
        async with application.router.lifespan_context(application):
            pass

    asyncio.run(run_lifespan(path))
    assert "Application started" not in caplog.messages

    asyncio.run(run_lifespan(default_config_path))
    assert caplog.messages.count("Application started") == 1
