import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, StrEnum
from time import perf_counter
from uuid import UUID

import numpy as np
import pytest
from pydantic import BaseModel, ConfigDict

from app.core.dispatcher import DispatcherStats, EventDispatcher
from app.core.events import SensorEvent, SensorSource
from app.core.sensor_state import SensorStateStore


@dataclass(frozen=True, slots=True)
class MutablePayload:
    values: list[int]


def test_rejects_mutable_payload() -> None:
    now = perf_counter()
    with pytest.raises(TypeError, match="payload must be immutable"):
        SensorEvent("id", SensorSource.IMU, "imu", now, now, MutablePayload([1]))


class TrackingStatus(StrEnum):
    VISIBLE = "visible"


class Confidence(Enum):
    HIGH = 1


class TrackingSample(BaseModel):
    model_config = ConfigDict(frozen=True)

    captured_at: datetime
    frame_id: UUID


@dataclass(frozen=True)
class VisionPayload:
    sample: TrackingSample
    status: TrackingStatus
    confidence: Confidence
    position: tuple[np.float32, np.int64, np.bool_]


def test_accepts_frozen_models_and_scalar_types() -> None:
    sample = TrackingSample(captured_at=datetime.now(UTC), frame_id=UUID(int=1))
    payload = VisionPayload(
        sample,
        TrackingStatus.VISIBLE,
        Confidence.HIGH,
        (np.float32(0.5), np.int64(2), np.bool_(True)),
    )
    now = perf_counter()
    event = SensorEvent("id", SensorSource.VISION, "camera", now, now, payload)
    assert event.payload is payload


def test_rejects_numpy_scalars_that_can_mutate_array_fields() -> None:
    record = np.array([(1,)], dtype=[("position", "i4")])[0]
    now = perf_counter()
    with pytest.raises(TypeError, match="payload must be immutable"):
        SensorEvent("id", SensorSource.VISION, "camera", now, now, record)


def test_fanout_filtering_and_unsubscribe() -> None:
    async def run() -> None:
        dispatcher = EventDispatcher(SensorStateStore(), queue_size=2)
        all_events = dispatcher.subscribe()
        imu = dispatcher.subscribe({SensorSource.IMU})
        audio = dispatcher.subscribe({SensorSource.AUDIO})
        now = perf_counter()
        event = dispatcher.publish(SensorSource.IMU, "imu", (1, 2, 3), occurred_at=now)
        assert event is not None and event.published_at >= now
        assert await all_events.get() is await imu.get() is event
        assert all_events.stats.last_delay_ms is not None
        assert audio.stats.pending == 0
        dispatcher.unsubscribe(imu.id)
        await imu.wait_closed()
        with pytest.raises(asyncio.QueueShutDown):
            await imu.get()
        dispatcher.stop_accepting()
        assert dispatcher.publish(SensorSource.IMU, "imu", 0, occurred_at=now) is None
        with pytest.raises(RuntimeError, match="shutting down"):
            dispatcher.subscribe()
        assert dispatcher.stats == DispatcherStats(1, 2, 0, 2)
        dispatcher.close()
        assert dispatcher.stats.subscribers == 0

    asyncio.run(run())


def test_slow_subscriber_drops_oldest_without_affecting_fast_subscriber() -> None:
    async def run() -> None:
        state = SensorStateStore()
        dispatcher = EventDispatcher(state, queue_size=2)
        fast = dispatcher.subscribe()
        slow = dispatcher.subscribe()
        other_slow = dispatcher.subscribe()
        events = []
        for i, source in enumerate((SensorSource.AUDIO, SensorSource.IMU) * 4):
            event = dispatcher.publish(source, source.value, i, occurred_at=float(i))
            events.append(event)
            assert await fast.get() is event
            assert slow.stats.pending <= slow.stats.capacity

        assert [await slow.get() for _ in range(4)] == events[-4:]
        assert slow.stats.dropped == other_slow.stats.dropped == 4
        assert fast.stats.dropped == 0
        assert dispatcher.stats == DispatcherStats(8, 24, 8, 3)
        for source in (SensorSource.AUDIO, SensorSource.IMU):
            sensor = state.get(source, source.value)
            assert sensor is not None and sensor.events_dropped == 4
        dispatcher.close()

    asyncio.run(run())


def test_ready_sources_take_turns_without_reordering_events_within_a_source() -> None:
    async def run() -> None:
        dispatcher = EventDispatcher(SensorStateStore(), queue_size=2)
        all_events = dispatcher.subscribe({SensorSource.AUDIO, SensorSource.IMU})
        first_imu = dispatcher.publish(SensorSource.IMU, "imu", 1, occurred_at=1)
        second_imu = dispatcher.publish(SensorSource.IMU, "imu", 2, occurred_at=2)
        audio = dispatcher.publish(SensorSource.AUDIO, "mic", 3, occurred_at=3)
        assert [await all_events.get() for _ in range(3)] == [
            first_imu,
            audio,
            second_imu,
        ]
        dispatcher.close()

    asyncio.run(run())
