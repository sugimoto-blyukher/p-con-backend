import asyncio
import json
import socket
from functools import partial
from pathlib import Path
from unittest.mock import Mock

import pytest
import uvicorn
from conftest import FakeAudioService
from websockets.asyncio.client import connect

from app.core import lifecycle
from app.decision.service import DecisionService
from app.main import create_app


def test_audio_event_to_target_device_over_uvicorn(
    tmp_path: Path,
    fake_audio: FakeAudioService,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    speaker: Mock,
) -> None:
    now = 10.0
    monkeypatch.setattr(
        lifecycle, "DecisionService", partial(DecisionService, clock=lambda: now)
    )
    path = tmp_path / "integration.toml"
    path.write_text(
        "[audio]\nenabled = true\n"
        "[fusion]\nenabled = true\n"
        "[decision]\nenabled = true\nturn_score_threshold = 0.75\ncooldown_ms = 3000\n"
        '[control]\nenabled = true\ntarget_hat_id = "hat-test"\n',
        encoding="utf-8",
    )
    app = create_app(path)

    async def wait_for_reason(event_id: str, reason: str) -> None:
        while not any(
            f"event_id={event_id} " in message and message.endswith(f"reason={reason}")
            for message in caplog.messages
        ):
            await asyncio.sleep(0.005)

    async def run() -> None:
        nonlocal now
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="on"))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            base = f"ws://127.0.0.1:{port}"
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if task.done():
                            await task
                            pytest.fail("Uvicorn stopped before listening")
                        await asyncio.sleep(0.005)

                    fake_audio.send("offline")
                    await wait_for_reason("offline", "not_connected")

                    async with (
                        connect(f"{base}/ws/control/hat-test", proxy=None) as target,
                        connect(f"{base}/ws/control/hat-other", proxy=None) as other,
                        connect(f"{base}/ws/audio", proxy=None) as audio_client,
                    ):
                        fake_audio.send("offline")  # Already generated while offline.
                        fake_audio.send("below-threshold", turn_score=0.74)
                        suppressed = fake_audio.send("after-reconnect")
                        await wait_for_reason("offline", "duplicate")
                        await wait_for_reason("below-threshold", "below_threshold")
                        await wait_for_reason("after-reconnect", "cooldown")
                        for event_id in (
                            "offline",
                            "below-threshold",
                            "after-reconnect",
                        ):
                            event = json.loads(await audio_client.recv())
                            assert (
                                event["event_id"]
                                == event["payload"]["utterance_id"]
                                == event_id
                            )
                        assert event["occurred_at"] == suppressed.speech_end_t
                        with pytest.raises(TimeoutError):
                            await asyncio.wait_for(target.recv(), 0.05)

                        now = 13.0
                        accepted = fake_audio.send("eligible")
                        command = json.loads(await target.recv())
                        assert set(command) == {"command_id", "hat_id", "action"}
                        assert command["hat_id"] == "hat-test"
                        assert command["action"] == "activate"
                        speaker.assert_called_once()
                        assert isinstance(command["command_id"], str)
                        assert command["command_id"]
                        event = json.loads(await audio_client.recv())
                        assert (
                            event["event_id"]
                            == event["payload"]["utterance_id"]
                            == "eligible"
                        )
                        assert event["occurred_at"] == accepted.speech_end_t
                        assert (
                            f"event_id=eligible command_id={command['command_id']}"
                            in caplog.text
                        )
                        fake_audio.send("too-soon")
                        await wait_for_reason("too-soon", "cooldown")
                        for client in (target, other):
                            with pytest.raises(TimeoutError):
                                await asyncio.wait_for(client.recv(), 0.05)
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 5)

        assert app.state.dispatcher.stats.subscribers == 0
        assert app.state.hat_store.list_all() == []
        assert fake_audio.stopped

    caplog.set_level("INFO", logger="app")
    asyncio.run(run())
