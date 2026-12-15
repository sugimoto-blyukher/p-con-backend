from pathlib import Path
from queue import Empty, Queue
from time import perf_counter
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from app.main import create_app
from audio import service
from audio.config import AudioConfig
from audio.models import AudioEvent


class FakeAudioService:
    def __init__(self) -> None:
        self.events: Queue[AudioEvent] = Queue(maxsize=64)
        self.is_running = False
        self.event_queue_dropped = 0
        self.start_error: Exception | None = None
        self.stop_error: Exception | None = None
        self.stopped = False

    def start(self) -> None:
        self.is_running = True
        if self.start_error is not None:
            raise self.start_error

    def stop(self) -> None:
        self.is_running = False
        self.stopped = True
        if self.stop_error is not None:
            raise self.stop_error

    def poll_event(self) -> AudioEvent | None:
        try:
            return self.events.get_nowait()
        except Empty:
            return None

    def send(
        self, event_id: str, *, end: float | None = None, turn_score: float = 0.8
    ) -> AudioEvent:
        now = perf_counter()
        occurred_at = now if end is None else end
        event = AudioEvent(
            utterance_id=event_id,
            timestamp=occurred_at,
            speech_start_t=occurred_at - 1,
            speech_end_t=occurred_at,
            detected_at=now,
            speaker_id="person1",
            cluster_key="c1",
            text="こんにちは",
            features=("noun_end",),
            turn_score=turn_score,
            is_turn_candidate=True,
            is_valid=True,
            is_backchannel=False,
            is_filler=False,
            end_reason="silence",
            endpoint_delay_ms=1,
            asr_latency_ms=2,
            queue_wait_ms=3,
            latency_ms=6,
        )
        self.events.put_nowait(event)
        return event


@pytest.fixture
def default_config_path(tmp_path: Path) -> Path:
    # An empty TOML exercises the application defaults without starting hardware.
    path = tmp_path / "defaults.toml"
    path.touch()
    return path


@pytest.fixture
def speaker(monkeypatch: pytest.MonkeyPatch) -> Mock:
    play = Mock()
    monkeypatch.setattr("sounddevice.play", play)
    return play


@pytest.fixture
def fake_audio(monkeypatch: pytest.MonkeyPatch) -> FakeAudioService:
    fake = FakeAudioService()

    def construct(_config: AudioConfig) -> FakeAudioService:
        return fake

    monkeypatch.setattr(service, "AudioService", construct)
    return fake


@pytest.fixture
def audio_app(
    tmp_path: Path, fake_audio: FakeAudioService, request: pytest.FixtureRequest
) -> FastAPI:
    path = tmp_path / "audio.toml"
    queue_size = getattr(request, "param", 4)
    path.write_text(
        "[audio]\nenabled = true\n"
        f"[dispatcher]\nsubscriber_queue_size = {queue_size}\n"
        "[dispatcher.audio_bridge]\npoll_interval_ms = 2\nmax_batch_size = 2\n",
        encoding="utf-8",
    )
    return create_app(path)
