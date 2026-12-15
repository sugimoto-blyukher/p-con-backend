import asyncio
import threading
from pathlib import Path

import pytest
from conftest import FakeAudioService
from fastapi import FastAPI

from app.core import lifecycle
from app.core.dispatcher import Subscription
from app.core.events import SensorEvent, SensorSource
from app.core.sensor_state import AUDIO_SENSOR_ID, SensorStatus
from app.fusion.models import FusionResult
from app.main import create_app


def test_lifespan_releases_bridge_subscriptions_and_service(
    audio_app: FastAPI, fake_audio: FakeAudioService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run() -> None:
        loop_thread = threading.get_ident()
        start, stop = fake_audio.start, fake_audio.stop

        def start_off_loop() -> None:
            assert threading.get_ident() != loop_thread
            start()

        def stop_off_loop() -> None:
            assert threading.get_ident() != loop_thread
            assert not audio_app.state.dispatcher.accepting
            stop()

        monkeypatch.setattr(fake_audio, "start", start_off_loop)
        monkeypatch.setattr(fake_audio, "stop", stop_off_loop)
        async with audio_app.router.lifespan_context(audio_app):
            assert audio_app.state.audio_service is fake_audio and fake_audio.is_running
            dispatcher = audio_app.state.dispatcher
            subscription = dispatcher.subscribe()
            fake_audio.send("first")
            event = await asyncio.wait_for(subscription.get(), 3)
            assert event.event_id == "first" and event.published_at >= event.occurred_at
            bridge = next(
                task
                for task in asyncio.all_tasks()
                if task.get_name() == "audio-event-bridge"
            )
            waiting = asyncio.create_task(subscription.get())

        assert not fake_audio.is_running and fake_audio.stopped
        assert audio_app.state.audio_service is None
        assert bridge.done() and dispatcher.stats.subscribers == 0
        with pytest.raises(asyncio.QueueShutDown):
            await asyncio.wait_for(waiting, 3)
        state = audio_app.state.sensor_store.get(SensorSource.AUDIO, AUDIO_SENSOR_ID)
        assert state.status is SensorStatus.STOPPED and state.latest is event

    asyncio.run(run())


def test_startup_failure_stops_partially_initialized_service(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    fake_audio.start_error = OSError("failed to start audio")

    async def run() -> None:
        with pytest.raises(OSError, match="failed to start audio"):
            async with audio_app.router.lifespan_context(audio_app):
                pytest.fail("Startup should fail")
        assert fake_audio.stopped and audio_app.state.audio_service is None
        assert not audio_app.state.dispatcher.accepting
        assert all(
            task.get_name() != "audio-event-bridge" for task in asyncio.all_tasks()
        )

    asyncio.run(run())


def test_stop_failure_still_releases_async_resources(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    fake_audio.stop_error = OSError("failed to stop audio")

    async def run() -> None:
        with pytest.raises(OSError, match="failed to stop audio"):
            async with audio_app.router.lifespan_context(audio_app):
                subscriber = audio_app.state.dispatcher.subscribe()
        await asyncio.wait_for(subscriber.wait_closed(), 3)
        assert audio_app.state.audio_service is None
        assert all(
            task.get_name() != "audio-event-bridge" for task in asyncio.all_tasks()
        )

    asyncio.run(run())


def test_control_continues_after_one_faulty_event(
    tmp_path: Path,
    fake_audio: FakeAudioService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "control.toml"
    path.write_text(
        "[audio]\nenabled = true\n[fusion]\nenabled = true\n"
        "[decision]\nenabled = true\n[control]\nenabled = true\n",
        encoding="utf-8",
    )
    app = create_app(path)
    fuse_audio = lifecycle.fuse_audio

    def reject_one_event(event: SensorEvent[object]) -> FusionResult | None:
        if event.event_id == "faulty":
            raise RuntimeError("fusion failed for one event")
        return fuse_audio(event)

    monkeypatch.setattr(lifecycle, "fuse_audio", reject_one_event)

    async def run() -> None:
        async with asyncio.timeout(3), app.router.lifespan_context(app):
            dispatcher = app.state.dispatcher
            fake_audio.send("faulty")
            fake_audio.send("healthy")
            while not any(
                "Control discarded event_id=healthy " in message
                and message.endswith("reason=not_connected")
                for message in caplog.messages
            ):
                await asyncio.sleep(0.005)
            assert "Audio fusion event failed event_id=faulty" in caplog.messages
            assert dispatcher.stats.subscribers == 1
            assert dispatcher.stats.dropped == 0
        assert dispatcher.stats.subscribers == 0

    caplog.set_level("INFO", logger="app")
    asyncio.run(run())


def test_fusion_unsubscribes_when_subscription_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "fusion.toml"
    path.write_text("[fusion]\nenabled = true\n", encoding="utf-8")
    app = create_app(path)

    async def fail(_subscription: Subscription) -> SensorEvent[object]:
        raise RuntimeError("subscription failed")

    monkeypatch.setattr(Subscription, "get", fail)

    async def run() -> None:
        async with app.router.lifespan_context(app):
            assert app.state.dispatcher.stats.subscribers == 1
            fusion = next(
                task
                for task in asyncio.all_tasks()
                if task.get_name() == "audio-fusion"
            )
            await asyncio.wait_for(fusion, 3)
            assert app.state.dispatcher.stats.subscribers == 0
            assert "Audio fusion subscription failed" in caplog.messages

    asyncio.run(run())


@pytest.mark.parametrize(
    ("enabled_features", "warnings"),
    [
        ((), ()),
        (("audio",), ()),
        (("audio", "decision", "control"), ("Control decisions require [fusion]",)),
        (("control",), ("WebSocket control requires [decision]",)),
        (("fusion",), ("Audio fusion has no live input",)),
        (("audio", "fusion", "decision"), ("Generated commands will be discarded",)),
        (("audio", "fusion", "decision", "control"), ()),
    ],
)
def test_control_flags_warn_about_missing_stages(
    tmp_path: Path,
    fake_audio: FakeAudioService,
    caplog: pytest.LogCaptureFixture,
    enabled_features: tuple[str, ...],
    warnings: tuple[str, ...],
) -> None:
    path = tmp_path / "flags.toml"
    path.write_text(
        "".join(f"[{feature}]\nenabled = true\n" for feature in enabled_features),
        encoding="utf-8",
    )
    app = create_app(path)

    async def run() -> None:
        async with app.router.lifespan_context(app):
            assert fake_audio.is_running == ("audio" in enabled_features)
            actual = [
                record.message
                for record in caplog.records
                if record.levelname == "WARNING"
            ]
            assert len(actual) == len(warnings)
            assert all(
                message.startswith(expected)
                for message, expected in zip(actual, warnings, strict=True)
            )

    asyncio.run(run())


def test_control_disabled_logs_discarded_command(
    tmp_path: Path, fake_audio: FakeAudioService, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "decision.toml"
    path.write_text(
        "[audio]\nenabled = true\n[fusion]\nenabled = true\n"
        "[decision]\nenabled = true\n",
        encoding="utf-8",
    )
    app = create_app(path)

    async def run() -> None:
        async with asyncio.timeout(3), app.router.lifespan_context(app):
            assert app.state.control_transport is None
            fake_audio.send("sample")
            while not any(
                message.endswith("reason=control_disabled")
                for message in caplog.messages
            ):
                await asyncio.sleep(0.005)
            generated = next(
                message
                for message in caplog.messages
                if message.startswith("Control command generated ")
            )
            metadata = generated.removeprefix("Control command generated ")
            assert "event_id=sample " in metadata and " hat_id=hat-01" in metadata
            assert (
                f"Control discarded {metadata} reason=control_disabled"
                in caplog.messages
            )

    caplog.set_level("INFO", logger="app")
    asyncio.run(run())
