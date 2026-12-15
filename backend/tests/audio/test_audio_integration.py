from pathlib import Path
from queue import Queue
from threading import Event
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from audio import service
from audio.asr import AsrResult
from audio.config import FRAME_SAMPLES, AsrConfig, AudioConfig
from audio.microphone import AudioFrame, Microphone
from audio.models import AudioEvent
from audio.service import AudioService


class FakeMicrophone:
    def __init__(self, config: AudioConfig) -> None:
        self.frames: Queue[AudioFrame] = Queue(config.microphone.frame_queue_size)
        self.received = self.overflows = self.dropped = 0
        self.is_active = False
        self.closed = False

    def start(self) -> None:
        self.is_active = True

    def close(self) -> None:
        self.is_active = False
        self.closed = True

    def send(self, values: list[int]) -> None:
        start = perf_counter() - len(values) * 0.032
        for i, value in enumerate(values, start=1):
            self.received += 1
            self.frames.put_nowait(
                AudioFrame(
                    value.to_bytes(2, "little") * FRAME_SAMPLES,
                    start + i * 0.032,
                    self.received,
                )
            )


class FakeVad:
    frame_samples = FRAME_SAMPLES

    def __init__(self, _threshold: float) -> None:
        pass

    def process(self, pcm: bytes) -> tuple[bool, float, float]:
        return bool(pcm[0]), float(bool(pcm[0])), 0.0

    def reset(self) -> None:
        pass


class FakeTracker:
    def __init__(self, _embedder: object, **_options: object) -> None:
        pass

    def assign(self, audio: np.ndarray) -> SimpleNamespace:
        return SimpleNamespace(cluster_key=f"c{round(float(max(audio)) * 32768)}")

    def current_label_map(self) -> dict[str, str]:
        return {"c1": "person1", "c2": "person2"}


class FakeWorker:
    def __init__(self, _config: AsrConfig) -> None:
        self._pending: list[AsrResult] = []
        self.submitted = self.dropped = 0
        self.closed = False
        self.started = False

    def start(self) -> None:
        self.started = True

    def submit(self, utterance_id: str, audio: np.ndarray) -> bool:
        self.submitted += 1
        text = "今日は大学に行く" if round(float(max(audio)) * 32768) == 1 else "うん"
        self._pending.append(AsrResult(utterance_id, text, 1, 2))
        return True

    def poll_results(self) -> list[AsrResult]:
        if len(self._pending) < 2:
            return []
        results = self._pending[::-1]
        self._pending.clear()
        return results

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def hardware(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    mic = FakeMicrophone(AudioConfig())
    worker = FakeWorker(AsrConfig())
    monkeypatch.setattr(service, "Microphone", lambda _cfg: mic)
    monkeypatch.setattr(service, "AsrWorkerClient", lambda _cfg: worker)
    monkeypatch.setattr(service, "SileroVadBackend", FakeVad)
    monkeypatch.setattr(service, "SpeakerEmbedder", lambda **_kwargs: object())
    monkeypatch.setattr(service, "OnlineSpeakerTracker", FakeTracker)
    return SimpleNamespace(mic=mic, worker=worker)


def wait_for_events(client: TestClient, count: int) -> None:
    deadline = perf_counter() + 3
    wait = Event()
    while perf_counter() < deadline:
        if client.get("/audio/status").json()["events_published"] == count:
            return
        wait.wait(0.01)
    pytest.fail("Audio event was not published")


def test_disabled_fastapi_does_not_construct_service(
    monkeypatch: pytest.MonkeyPatch,
    default_config_path: Path,
) -> None:
    def unexpected(_cfg: AudioConfig) -> AudioService:
        pytest.fail("Disabled audio must skip initialization")

    monkeypatch.setattr(service, "AudioService", unexpected)
    app = create_app(default_config_path)
    with TestClient(app) as client:
        assert app.state.audio_service is None
        assert client.get("/health").json() == {"status": "ok"}


def test_fastapi_audio_pipeline(
    tmp_path: Path,
    hardware: SimpleNamespace,
) -> None:
    config_path = tmp_path / "audio.toml"
    config_path.write_text("[audio]\nenabled = true\n", encoding="utf-8")
    app = create_app(config_path)
    with TestClient(app) as client:
        audio = app.state.audio_service
        assert audio.is_running
        with pytest.raises(RuntimeError, match="already running"):
            audio.start()
        with client.websocket_connect("/ws/audio") as websocket:
            hardware.mic.send([1] * 13 + [0] * 6 + [2] * 13 + [0] * 6)
            assert client.get("/health").json() == {"status": "ok"}
            wait_for_events(client, 2)
            second_envelope = websocket.receive_json()
            first_envelope = websocket.receive_json()
        second = AudioEvent(**second_envelope["payload"])
        first = AudioEvent(**first_envelope["payload"])
        assert client.get("/audio/latest").json() == second_envelope
        assert first.utterance_id != second.utterance_id
        assert first.timestamp == first.speech_end_t < second.speech_end_t
        assert first.speech_start_t < first.speech_end_t <= first.detected_at
        assert (first.speaker_id, first.cluster_key) == ("person1", "c1")
        assert (second.speaker_id, second.cluster_key) == ("person2", "c2")
        assert first.text == "今日は大学に行く"
        assert first.is_valid and first.is_turn_candidate
        assert second.text == "うん"
        assert (
            second.is_valid and second.is_backchannel and not second.is_turn_candidate
        )
    assert app.state.audio_service is None
    assert not audio.is_running
    assert hardware.mic.closed and hardware.worker.closed
    audio.stop()


def test_microphone_start_failure_releases_resources(
    monkeypatch: pytest.MonkeyPatch, hardware: SimpleNamespace
) -> None:
    def fail() -> None:
        hardware.mic.is_active = True
        raise OSError("device failed")

    monkeypatch.setattr(hardware.mic, "start", fail)
    audio = AudioService(AudioConfig())
    with pytest.raises(OSError, match="device failed"):
        audio.start()
    assert hardware.worker.started and hardware.worker.closed
    assert hardware.mic.closed and not audio.is_running
    audio.stop()


def test_microphone_drops_frames_without_blocking() -> None:
    mic = Microphone(
        AudioConfig.model_validate({"microphone": {"frame_queue_size": 1}})
    )
    timing = SimpleNamespace(currentTime=1.0, inputBufferAdcTime=0.964)
    status = SimpleNamespace(input_overflow=False)
    for _ in range(2):
        mic._callback(bytes(FRAME_SAMPLES * 2), FRAME_SAMPLES, timing, status)
    assert mic.frames.get_nowait().sequence == 1
    assert mic.dropped == 1
    mic._callback(bytes(FRAME_SAMPLES * 2), FRAME_SAMPLES, timing, status)
    assert mic.frames.get_nowait().sequence == 3


def test_vocabulary_failure_only_affects_enabled_turn_taking(
    monkeypatch: pytest.MonkeyPatch, hardware: SimpleNamespace
) -> None:
    from audio.turn_taking import classifier

    monkeypatch.setattr(classifier, "_default_vocabulary", None)

    def missing() -> dict[str, frozenset[str]]:
        raise FileNotFoundError("missing vocabulary")

    monkeypatch.setattr(classifier, "load_vocabulary", missing)
    audio = AudioService(
        AudioConfig.model_validate({"turn_taking": {"enabled": False}})
    )
    audio.start()
    assert audio.is_running
    audio.stop()

    hardware.worker.closed = False
    audio = AudioService(AudioConfig())
    with pytest.raises(FileNotFoundError, match="missing vocabulary"):
        audio.start()
    assert hardware.worker.closed and not audio.is_running
