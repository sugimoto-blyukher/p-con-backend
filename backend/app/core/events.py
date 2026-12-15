from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum, StrEnum
from functools import lru_cache
from uuid import UUID

import numpy as np
from pydantic import BaseModel


class SensorSource(StrEnum):
    AUDIO = "audio"
    VISION = "vision"
    IMU = "imu"


@lru_cache(maxsize=128)
def _frozen_fields(model_type: type) -> tuple[str, ...] | None:
    if issubclass(model_type, BaseModel) and model_type.model_config.get("frozen"):
        return tuple(model_type.model_fields)
    if is_dataclass(model_type) and model_type.__dataclass_params__.frozen:
        return tuple(field.name for field in fields(model_type))
    return None


def _is_immutable(value: object) -> bool:
    if type(value) in (
        type(None),
        bool,
        int,
        float,
        str,
        bytes,
        date,
        datetime,
        time,
        timedelta,
        UUID,
    ):
        return True
    if isinstance(value, Enum):
        return _is_immutable(value.value)
    if isinstance(value, np.generic):
        # Structured scalars can write back into their parent array.
        return not isinstance(value, np.void) and not value.dtype.hasobject
    if type(value) in (tuple, frozenset):
        return all(_is_immutable(item) for item in value)
    if isinstance(value, BaseModel) and (
        value.model_extra or value.__pydantic_private__
    ):
        return False
    names = _frozen_fields(type(value))
    return names is not None and all(
        _is_immutable(getattr(value, name)) for name in names
    )


@dataclass(frozen=True, slots=True)
class SensorEvent[T]:
    event_id: str
    source: SensorSource
    sensor_id: str
    occurred_at: float
    published_at: float
    payload: T

    def __post_init__(self) -> None:
        if not _is_immutable(self.payload):
            raise TypeError("Sensor event payload must be immutable")
