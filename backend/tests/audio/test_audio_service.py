from time import perf_counter

from audio.asr import AsrResult
from audio.config import AudioConfig, EventConfig
from audio.service import AudioService, PendingUtterance
from audio.turn_taking.config import TurnConfig
from audio.turn_taking.detector import TurnTakingDetector


def test_event_queue_discards_oldest() -> None:
    audio = AudioService(AudioConfig(events=EventConfig(queue_size=1)))
    now = perf_counter()
    utterance = PendingUtterance(now - 1, now - 0.2, now, "silence")
    audio._finish(utterance, AsrResult("old", "はい", 1, 2), None, None)
    audio._finish(utterance, AsrResult("new", "明日行く", 1, 2), None, None)
    event = audio.poll_event()
    assert event is not None and event.utterance_id == "new"
    assert audio._events_dropped == 1
    assert audio.poll_event() is None


def test_failed_asr_and_forced_split_cannot_create_candidates() -> None:
    audio = AudioService(AudioConfig())
    detector = TurnTakingDetector(TurnConfig())
    now = perf_counter()
    forced = PendingUtterance(now - 1, now, now, "max_duration")
    audio._finish(forced, AsrResult("split", "明日行く", 1, 2), None, detector)
    event = audio.poll_event()
    assert event is not None and event.is_valid and event.turn_score >= 0.6
    assert not event.is_turn_candidate

    natural = PendingUtterance(now - 1, now, now, "silence")
    audio._finish(natural, AsrResult("error", "", 1, 2, "ValueError"), None, detector)
    event = audio.poll_event()
    assert event is not None and not event.is_valid and not event.is_turn_candidate
