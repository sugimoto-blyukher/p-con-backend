from dataclasses import replace
from time import perf_counter

import pytest
from conftest import FakeAudioService

from app.core.events import SensorEvent, SensorSource
from app.fusion.service import fuse_audio


def test_audio_only_fusion(fake_audio: FakeAudioService) -> None:
    audio = fake_audio.send("utterance")
    event = SensorEvent(
        "event-1",
        SensorSource.AUDIO,
        "microphone",
        audio.speech_end_t,
        perf_counter(),
        audio,
    )
    result = fuse_audio(event)
    assert result is not None
    assert result.model_dump() == {
        "event_id": "event-1",
        "occurred_at": audio.speech_end_t,
        "sources": (SensorSource.AUDIO,),
        "turn_score": audio.turn_score,
        "is_turn_candidate": audio.is_turn_candidate,
        "is_valid": audio.is_valid,
        "is_backchannel": audio.is_backchannel,
        "is_filler": audio.is_filler,
    }


@pytest.mark.parametrize("score", [float("nan"), -0.1, 1.1])
def test_reject_out_of_range_audio_score(
    fake_audio: FakeAudioService, score: float
) -> None:
    audio = replace(fake_audio.send("invalid"), turn_score=score)
    event = SensorEvent("invalid", SensorSource.AUDIO, "microphone", 1.0, 2.0, audio)
    assert fuse_audio(event) is None


def test_reject_unexpected_sensor_or_payload(fake_audio: FakeAudioService) -> None:
    audio = fake_audio.send("invalid")
    assert (
        fuse_audio(SensorEvent("other", SensorSource.IMU, "imu", 1.0, 2.0, audio))
        is None
    )
    assert (
        fuse_audio(SensorEvent("bad", SensorSource.AUDIO, "mic", 1.0, 2.0, ())) is None
    )
