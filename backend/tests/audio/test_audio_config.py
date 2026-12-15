from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DEFAULT_CONFIG_PATH, load_config
from audio.config import AudioConfig


def test_audio_defaults_and_legacy_config(
    tmp_path: Path, default_config_path: Path
) -> None:
    legacy = tmp_path / "legacy.toml"
    legacy.write_text("[server]\nport = 8001\n", encoding="utf-8")
    config = load_config(legacy)
    assert config.server.port == 8001
    assert config.audio == AudioConfig()
    assert load_config(default_config_path).audio == AudioConfig()


def test_shipped_config_enables_audio() -> None:
    assert load_config(DEFAULT_CONFIG_PATH).audio.enabled


def test_audio_overrides(tmp_path: Path) -> None:
    path = tmp_path / "audio.toml"
    path.write_text(
        "[audio]\nenabled = true\n[audio.microphone]\ndevice = 0\n"
        "[audio.turn_taking.weights]\nnoun_end = 0.8\n",
        encoding="utf-8",
    )
    config = load_config(path).audio
    assert config.enabled
    assert config.microphone.device == 0
    assert config.turn_taking.detector_config().weights.noun_end == 0.8


@pytest.mark.parametrize(
    "bad",
    [
        {"channels": True},
        {"enabled": "false"},
        {"sample_rate": 48000},
        {"microphone": {"frame_queue_size": 0}},
        {"asr": {"model": "large"}},
        {"asr": {"vad_filter": 0}},
        {"asr": {"condition_on_previous_text": True}},
        {"vad": {"threshold": float("nan")}},
        {"vad": {"max_utterance_s": 0.1}},
        {"events": {"queue_size": -1}},
        {"turn_taking": {"weights": {"typo": 0.5}}},
    ],
)
def test_audio_rejects_invalid_settings(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AudioConfig.model_validate(bad)
