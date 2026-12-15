from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

type HatId = Annotated[str, StringConstraints(pattern=r"^[^\s/]+$")]


class HatState(BaseModel, validate_assignment=True):
    hat_id: str = Field(min_length=1)
    connected: bool = False
    last_seen_at: AwareDatetime | None = None

    @field_validator("last_seen_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


class ControlCommand(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    command_id: str = Field(min_length=1)
    hat_id: HatId
    action: Literal["activate"] = "activate"
