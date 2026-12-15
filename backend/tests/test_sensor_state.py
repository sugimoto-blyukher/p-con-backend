from dataclasses import FrozenInstanceError

import pytest

from app.core.dispatcher import EventDispatcher
from app.core.events import SensorSource
from app.core.sensor_state import SensorStateStore, SensorStatus


def test_state_is_non_destructive_and_separated_by_source_and_id() -> None:
    store = SensorStateStore()
    dispatcher = EventDispatcher(store, queue_size=2)
    assert store.get(SensorSource.VISION, "front") is None
    front = dispatcher.publish(SensorSource.VISION, "front", (1,), occurred_at=2)
    dispatcher.publish(SensorSource.VISION, "front", (0,), occurred_at=1)
    rear = dispatcher.publish(SensorSource.VISION, "rear", (3,), occurred_at=3)
    imu = dispatcher.publish(SensorSource.IMU, "front", (4,), occurred_at=4)

    state = store.get(SensorSource.VISION, "front")
    assert state is not None and state.latest is front and state.events_published == 2
    assert store.get(SensorSource.VISION, "front") is state
    with pytest.raises(FrozenInstanceError):
        state.events_published = 10
    assert store.get(SensorSource.VISION, "rear").latest is rear
    assert store.get(SensorSource.IMU, "front").latest is imu


def test_waiting_and_stopped_are_distinct() -> None:
    store = SensorStateStore()
    waiting = store.register(SensorSource.AUDIO, "mic", enabled=True)
    assert waiting.running and waiting.status is SensorStatus.WAITING
    store.set_status(SensorSource.AUDIO, "mic", SensorStatus.STOPPED)
    stopped = store.get(SensorSource.AUDIO, "mic")
    assert stopped is not None and not stopped.running
    assert stopped.status is SensorStatus.STOPPED and stopped.latest is None
