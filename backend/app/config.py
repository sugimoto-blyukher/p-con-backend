import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import HatId
from audio.config import AudioConfig

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.toml"


class ServerConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    host: str = Field(default="0.0.0.0", min_length=1)
    port: int = Field(default=8000, ge=1, le=65535)


class LoggingConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"


class CoordinationConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = False


class AudioBridgeConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    poll_interval_ms: int = Field(default=10, gt=0)
    max_batch_size: int = Field(default=32, gt=0)


class DispatcherConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    subscriber_queue_size: int = Field(default=64, gt=0)
    overflow_policy: Literal["drop_oldest"] = "drop_oldest"
    audio_bridge: AudioBridgeConfig = Field(default_factory=AudioBridgeConfig)


class FusionConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = False


class DecisionConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = False
    turn_score_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    cooldown_ms: int = Field(default=3000, ge=0)


class ControlConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    enabled: bool = False
    target_hat_id: HatId = "hat-01"


class AppConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    server: ServerConfig = Field(default_factory=ServerConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    coordination: CoordinationConfig = Field(default_factory=CoordinationConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    dispatcher: DispatcherConfig = Field(default_factory=DispatcherConfig)
    fusion: FusionConfig = Field(default_factory=FusionConfig)
    decision: DecisionConfig = Field(default_factory=DecisionConfig)
    control: ControlConfig = Field(default_factory=ControlConfig)


def load_config(path: Path) -> AppConfig:
    with path.open("rb") as config_file:
        return AppConfig.model_validate(tomllib.load(config_file))
