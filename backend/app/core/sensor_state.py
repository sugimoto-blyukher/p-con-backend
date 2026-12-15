from dataclasses import dataclass, replace
from enum import StrEnum
from time import perf_counter

from app.core.events import SensorEvent, SensorSource

AUDIO_SENSOR_ID = "microphone"


class SensorStatus(StrEnum):
    DISABLED = "disabled"
    WAITING = "waiting"
    RUNNING = "running"
    STOPPED = "stopped"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class SensorState:
    source: SensorSource
    sensor_id: str
    enabled: bool
    status: SensorStatus
    updated_at: float
    latest: SensorEvent[object] | None = None
    events_published: int = 0
    ingress_dropped: int = 0
    delivery_dropped: int = 0
    error: str | None = None

    @property
    def running(self) -> bool:
        return self.status in (SensorStatus.WAITING, SensorStatus.RUNNING)

    @property
    def events_dropped(self) -> int:
        return self.ingress_dropped + self.delivery_dropped


class SensorStateStore:
    """State snapshots owned by the same event loop as the dispatcher."""

    def __init__(self) -> None:
        self._states: dict[tuple[SensorSource, str], SensorState] = {}

    def register(
        self, source: SensorSource, sensor_id: str, *, enabled: bool
    ) -> SensorState:
        key = (source, sensor_id)
        if key not in self._states:
            self._states[key] = SensorState(
                source,
                sensor_id,
                enabled,
                SensorStatus.WAITING if enabled else SensorStatus.DISABLED,
                perf_counter(),
            )
        return self._states[key]

    def get(self, source: SensorSource, sensor_id: str) -> SensorState | None:
        return self._states.get((source, sensor_id))

    def set_status(
        self,
        source: SensorSource,
        sensor_id: str,
        status: SensorStatus,
        *,
        error: str | None = None,
    ) -> None:
        key = (source, sensor_id)
        self._states[key] = replace(
            self._states[key], status=status, error=error, updated_at=perf_counter()
        )

    def record(self, event: SensorEvent[object]) -> None:
        key = (event.source, event.sensor_id)
        state = self.register(*key, enabled=True)
        latest = state.latest
        if latest is None or event.occurred_at >= latest.occurred_at:
            latest = event
        self._states[key] = replace(
            state,
            latest=latest,
            status=SensorStatus.RUNNING if state.running else state.status,
            updated_at=event.published_at,
            events_published=state.events_published + 1,
        )

    def set_ingress_drops(
        self, source: SensorSource, sensor_id: str, count: int
    ) -> None:
        key = (source, sensor_id)
        state = self._states[key]
        if state.ingress_dropped != count:
            self._states[key] = replace(
                state, ingress_dropped=count, updated_at=perf_counter()
            )

    def record_delivery_drop(self, event: SensorEvent[object]) -> None:
        key = (event.source, event.sensor_id)
        state = self._states[key]
        self._states[key] = replace(
            state,
            delivery_dropped=state.delivery_dropped + 1,
            updated_at=perf_counter(),
        )
