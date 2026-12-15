import asyncio
import logging
from contextlib import suppress
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from starlette.websockets import (
    WebSocketDisconnect,
    WebSocketDisconnected,
    WebSocketState,
)

from app.api.dependencies import get_audio_state, get_event_dispatcher
from app.core.dispatcher import EventDispatcher, Subscription
from app.core.events import SensorEvent, SensorSource
from app.core.sensor_state import SensorState, SensorStatus
from audio.models import AudioEvent

router = APIRouter()
logger = logging.getLogger(__name__)


class AudioStatus(BaseModel):
    enabled: bool
    running: bool
    status: SensorStatus
    events_published: int
    events_dropped: int


@router.get("/audio/status")
async def audio_status(
    state: Annotated[SensorState, Depends(get_audio_state)],
) -> AudioStatus:
    return AudioStatus(
        enabled=state.enabled,
        running=state.running,
        status=state.status,
        events_published=state.events_published,
        events_dropped=state.events_dropped,
    )


@router.get(
    "/audio/latest",
    response_model=SensorEvent[AudioEvent],
    responses={
        204: {"description": "No audio event"},
        503: {"description": "Audio disabled"},
    },
)
async def latest_audio(
    state: Annotated[SensorState, Depends(get_audio_state)],
) -> SensorEvent[AudioEvent] | Response:
    if not state.enabled:
        raise HTTPException(status_code=503, detail="Audio is disabled")
    if state.latest is None:
        return Response(status_code=204)
    return cast(SensorEvent[AudioEvent], state.latest)


async def _wait_for_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


async def _send_events(websocket: WebSocket, subscription: Subscription) -> None:
    while True:
        event = await subscription.get()
        if websocket.client_state is WebSocketState.DISCONNECTED:
            return
        data = jsonable_encoder(event)
        try:
            await websocket.send_json(data)
        except WebSocketDisconnected:
            return
        except RuntimeError:
            if websocket.client_state is not WebSocketState.DISCONNECTED:
                raise
            return


@router.websocket("/ws/audio")
async def stream_audio(
    websocket: WebSocket,
    state: Annotated[SensorState, Depends(get_audio_state)],
    dispatcher: Annotated[EventDispatcher, Depends(get_event_dispatcher)],
) -> None:
    if not state.enabled:
        await websocket.close(code=1008)
        return
    if not dispatcher.accepting:
        await websocket.close(code=1012)
        return

    subscription = dispatcher.subscribe({SensorSource.AUDIO})
    tasks: tuple[asyncio.Task[None], ...] = ()
    try:
        await websocket.accept()
        logger.info(
            "Audio WebSocket connected (%d subscribers)", dispatcher.stats.subscribers
        )
        sender = asyncio.create_task(_send_events(websocket, subscription))
        receiver = asyncio.create_task(_wait_for_disconnect(websocket))
        closing = asyncio.create_task(subscription.wait_closed())
        tasks = (sender, receiver, closing)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, WebSocketDisconnected, OSError, asyncio.QueueShutDown):
        pass
    finally:
        dispatcher.unsubscribe(subscription.id)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if (
            not dispatcher.accepting
            and websocket.application_state is WebSocketState.CONNECTED
            and websocket.client_state is not WebSocketState.DISCONNECTED
        ):
            with suppress(WebSocketDisconnect, WebSocketDisconnected, OSError):
                await websocket.close(code=1012)
        logger.info(
            "Audio WebSocket disconnected (%d subscribers)",
            dispatcher.stats.subscribers,
        )
