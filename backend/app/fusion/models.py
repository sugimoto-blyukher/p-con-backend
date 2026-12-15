from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from app.core.events import SensorSource


class FusionResult(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)

    event_id: str = Field(min_length=1)
    occurred_at: FiniteFloat
    sources: tuple[SensorSource, ...]
    turn_score: float = Field(ge=0.0, le=1.0)
    is_turn_candidate: bool
    is_valid: bool
    is_backchannel: bool
    is_filler: bool
