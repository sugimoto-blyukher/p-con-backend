import asyncio
import json
import socket
from pathlib import Path
from time import perf_counter

import httpx
import pytest
import uvicorn
from conftest import FakeAudioService
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import connect

from app.core.events import SensorSource
from app.core.sensor_state import AUDIO_SENSOR_ID
from app.main import create_app


def test_audio_disabled(tmp_path: Path) -> None:
    path = tmp_path / "default.toml"
    path.touch()
    app = create_app(path)
    with TestClient(app) as client:
        assert client.get("/audio/status").json() == {
            "enabled": False,
            "running": False,
            "status": "disabled",
            "events_published": 0,
            "events_dropped": 0,
        }
        assert client.get("/audio/latest").status_code == 503
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect("/ws/audio"):
                pytest.fail("Disabled audio must deny WebSocket connections")
        assert error.value.code == 1008
        assert app.state.audio_service is None
        assert app.state.dispatcher.stats.subscribers == 0


def test_latest_status_and_abnormal_stop(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    async def run() -> None:
        async with (
            audio_app.router.lifespan_context(audio_app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=audio_app),
                base_url="http://testserver",
            ) as client,
        ):
            assert (await client.get("/health")).json() == {"status": "ok"}
            assert (await client.get("/audio/latest")).status_code == 204
            assert (await client.get("/audio/status")).json()["status"] == "waiting"

            subscription = audio_app.state.dispatcher.subscribe({SensorSource.AUDIO})
            now = perf_counter()
            current = fake_audio.send("current", end=now - 1)
            fake_audio.send("older", end=now - 2)
            fake_audio.event_queue_dropped = 3
            async with asyncio.timeout(3):
                first = await subscription.get()
                older = await subscription.get()
            assert older.occurred_at < first.occurred_at < first.published_at
            latest = (await client.get("/audio/latest")).json()
            assert latest == (await client.get("/audio/latest")).json()
            assert latest["event_id"] == latest["payload"]["utterance_id"] == "current"
            assert latest["occurred_at"] == current.speech_end_t
            assert latest["payload"]["features"] == ["noun_end"]
            assert latest["payload"]["queue_wait_ms"] == 3
            assert (await client.get("/audio/status")).json() == {
                "enabled": True,
                "running": True,
                "status": "running",
                "events_published": 2,
                "events_dropped": 3,
            }

            fake_audio.is_running = False
            async with asyncio.timeout(3):
                while (await client.get("/audio/status")).json()["running"]:
                    await asyncio.sleep(0.002)
            assert (await client.get("/audio/status")).json()["status"] == "error"
            state = audio_app.state.sensor_store.get(
                SensorSource.AUDIO, AUDIO_SENSOR_ID
            )
            assert state.error == "audio_service_stopped"

    asyncio.run(run())


def test_idle_websocket_disconnect_releases_subscription(audio_app: FastAPI) -> None:
    with TestClient(audio_app) as client:
        with client.websocket_connect("/ws/audio"):
            assert audio_app.state.dispatcher.stats.subscribers == 1
        assert audio_app.state.dispatcher.stats.subscribers == 0


def test_audio_api_before_lifespan(
    audio_app: FastAPI, default_config_path: Path
) -> None:
    async def run() -> None:
        disabled_app = create_app(default_config_path)
        for application, enabled, expected_status, latest_code in (
            (disabled_app, False, "disabled", 503),
            (audio_app, True, "stopped", 204),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://testserver",
            ) as client:
                status = await client.get("/audio/status")
                assert status.status_code == 200
                assert status.json() == {
                    "enabled": enabled,
                    "running": False,
                    "status": expected_status,
                    "events_published": 0,
                    "events_dropped": 0,
                }
                assert (await client.get("/audio/latest")).status_code == latest_code
            assert application.state.audio_service is None
        assert audio_app.state.sensor_store is not disabled_app.state.sensor_store
        assert audio_app.state.dispatcher is not disabled_app.state.dispatcher

    asyncio.run(run())


def test_audio_websocket_over_uvicorn(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    async def run() -> None:
        server = uvicorn.Server(
            uvicorn.Config(audio_app, log_config=None, lifespan="on")
        )
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if task.done():
                            await task
                            pytest.fail("Uvicorn stopped before listening")
                        await asyncio.sleep(0.005)
                    async with connect(
                        f"ws://127.0.0.1:{port}/ws/audio", proxy=None
                    ) as websocket:
                        fake_audio.send("tcp-event")
                        event = json.loads(await websocket.recv())
                        assert event["source"] == "audio"
                        assert (
                            event["event_id"]
                            == event["payload"]["utterance_id"]
                            == "tcp-event"
                        )
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 5)
        assert audio_app.state.dispatcher.stats.subscribers == 0

    asyncio.run(run())
