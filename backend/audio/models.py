from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AudioEvent:
    utterance_id: str
    timestamp: float
    speech_start_t: float
    speech_end_t: float
    detected_at: float
    speaker_id: str | None
    cluster_key: str | None
    text: str
    features: tuple[str, ...]
    turn_score: float
    is_turn_candidate: bool
    is_valid: bool
    is_backchannel: bool
    is_filler: bool
    end_reason: str
    endpoint_delay_ms: float
    asr_latency_ms: float
    queue_wait_ms: float
    latency_ms: float
