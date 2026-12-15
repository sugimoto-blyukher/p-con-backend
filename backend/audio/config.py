from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .turn_taking.config import (
    DetectorConfig,
    FeatureWeights,
    LinguisticsConfig,
    TurnConfig,
)

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512


class AudioSettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class MicrophoneConfig(AudioSettings):
    frame_queue_size: int = Field(default=128, gt=0)
    device: int | None = Field(default=None, ge=0)


class AsrConfig(AudioSettings):
    model: Literal["small"] = "small"
    device: Literal["cpu"] = "cpu"
    compute_type: Literal["int8"] = "int8"
    cpu_threads: int = Field(default=6, gt=0)
    language: Literal["ja"] = "ja"
    beam_size: int = Field(default=5, gt=0)
    temperature: float = Field(default=0.0, ge=0.0, le=0.0)
    condition_on_previous_text: bool = False
    vad_filter: bool = False
    queue_size: int = Field(default=8, gt=0)

    @model_validator(mode="after")
    def check_decoder_options(self) -> "AsrConfig":
        if self.condition_on_previous_text or self.vad_filter:
            raise ValueError("ASR requires both previous-text conditioning and VAD off")
        return self


class VadConfig(AudioSettings):
    backend: Literal["silero"] = "silero"
    threshold: float = Field(default=0.50, ge=0, le=1)
    pre_roll_ms: int = Field(default=300, ge=0)
    min_speech_ms: int = Field(default=150, gt=0)
    hangover_ms: int = Field(default=150, gt=0)
    min_utterance_ms: int = Field(default=400, gt=0)
    max_utterance_s: float = Field(default=30.0, gt=0)
    tail_keep_ms: int = Field(default=150, ge=0)

    @model_validator(mode="after")
    def check_durations(self) -> "VadConfig":
        if (
            not self.min_speech_ms
            <= self.min_utterance_ms
            <= self.max_utterance_s * 1000
        ):
            raise ValueError("Expected min_speech_ms <= min_utterance_ms <= maximum")
        return self


class DiarizationConfig(AudioSettings):
    enabled: bool = True
    num_speakers: int = Field(default=2, gt=0)
    similarity_threshold: float = Field(default=0.45, ge=-1, le=1)
    label_order: Literal["f0-asc", "f0-desc", "centroid-asc", "first-seen"] = "f0-asc"
    cpu_threads: int = Field(default=2, gt=0)


class TurnTakingConfig(AudioSettings):
    enabled: bool = True
    threshold: float = Field(default=0.60, ge=0, le=1)
    exclude_fillers: bool = True
    exclude_backchannels: bool = True
    split_mode: Literal["A", "B", "C"] = "C"
    weights: FeatureWeights = Field(default_factory=FeatureWeights)

    def detector_config(self) -> TurnConfig:
        return TurnConfig(
            detector=DetectorConfig(
                threshold=self.threshold,
                exclude_fillers=self.exclude_fillers,
                exclude_backchannels=self.exclude_backchannels,
            ),
            weights=self.weights,
            linguistics=LinguisticsConfig(split_mode=self.split_mode),
        )


class EventConfig(AudioSettings):
    queue_size: int = Field(default=64, gt=0)


class DebugConfig(AudioSettings):
    log_events: bool = False
    log_transcription: bool = False


class AudioConfig(AudioSettings):
    enabled: bool = False
    sample_rate: Literal[16000] = SAMPLE_RATE
    channels: int = Field(default=1, ge=1, le=1)
    microphone: MicrophoneConfig = Field(default_factory=MicrophoneConfig)
    asr: AsrConfig = Field(default_factory=AsrConfig)
    vad: VadConfig = Field(default_factory=VadConfig)
    diarization: DiarizationConfig = Field(default_factory=DiarizationConfig)
    turn_taking: TurnTakingConfig = Field(default_factory=TurnTakingConfig)
    events: EventConfig = Field(default_factory=EventConfig)
    debug: DebugConfig = Field(default_factory=DebugConfig)
