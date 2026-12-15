import numpy as np
import pytest

from audio.config import FRAME_SAMPLES, VadConfig
from audio.vad import SpeechSegment, VadBackend, VadSegmenter


class FakeVad(VadBackend):
    frame_samples = FRAME_SAMPLES

    def process(self, pcm_bytes: bytes) -> tuple[bool, float, float]:
        speech = bool(pcm_bytes[0])
        return speech, float(speech), 0.0


def feed(segmenter: VadSegmenter, frames: str) -> list[SpeechSegment]:
    results = []
    for i, frame in enumerate(frames):
        pcm = int(frame).to_bytes(2, "little") * FRAME_SAMPLES
        _, segment = segmenter.feed_frame(pcm, (i + 1) * segmenter.frame_s)
        if segment is not None:
            results.append(segment)
    return results


def make_segmenter(**overrides: int | float) -> VadSegmenter:
    config = {
        "pre_roll_ms": 32,
        "min_speech_ms": 64,
        "hangover_ms": 64,
        "min_utterance_ms": 96,
        "tail_keep_ms": 32,
        **overrides,
    }
    return VadSegmenter(FakeVad(), VadConfig(**config))


def test_speech_segment_keeps_preroll_and_tail() -> None:
    [segment] = feed(make_segmenter(), "011100")
    assert segment.audio.dtype == np.float32
    assert len(segment.audio) == 5 * FRAME_SAMPLES
    assert segment.speech_start_t == pytest.approx(0.032)
    assert segment.speech_end_t == pytest.approx(0.128)
    assert segment.commit_t == pytest.approx(0.192)
    assert segment.end_reason == "silence"


def test_silence_and_short_speech_are_discarded() -> None:
    segmenter = make_segmenter()
    assert not feed(segmenter, "000010011000")
    assert segmenter.discarded_short_count == 2


def test_maximum_duration_forces_split() -> None:
    [segment] = feed(make_segmenter(max_utterance_s=0.128), "0111")
    assert segment.end_reason == "max_duration"
    assert len(segment.audio) == 4 * FRAME_SAMPLES


def test_interruption_invalidates_partial_and_waits_for_silence() -> None:
    segmenter = make_segmenter()
    assert not feed(segmenter, "0111")
    interrupted = segmenter.interrupt(0.128)
    assert interrupted is not None
    assert interrupted.overflow_count == 1
    assert interrupted.end_reason == "frame_loss"
    assert not feed(segmenter, "111100")
    assert len(feed(segmenter, "11100")) == 1
