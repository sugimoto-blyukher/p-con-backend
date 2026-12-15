from typing import cast

from fastapi import Request
from starlette.requests import HTTPConnection

from app.core.dispatcher import EventDispatcher
from app.core.events import SensorSource
from app.core.sensor_state import AUDIO_SENSOR_ID, SensorState, SensorStateStore
from app.core.state import HatStateStore
from app.transport.websocket import ControlTransport


def get_hat_store(request: Request) -> HatStateStore:
    return cast(HatStateStore, request.app.state.hat_store)


async def get_event_dispatcher(connection: HTTPConnection) -> EventDispatcher:
    return cast(EventDispatcher, connection.app.state.dispatcher)


async def get_control_transport(connection: HTTPConnection) -> ControlTransport | None:
    return cast(ControlTransport | None, connection.app.state.control_transport)


async def get_audio_state(connection: HTTPConnection) -> SensorState:
    store: SensorStateStore = connection.app.state.sensor_store
    state = store.get(SensorSource.AUDIO, AUDIO_SENSOR_ID)
    assert state is not None  # Registered before the app starts accepting requests.
    return state
