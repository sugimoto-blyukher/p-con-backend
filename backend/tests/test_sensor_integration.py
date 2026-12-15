import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter

import httpx
import pytest
from conftest import FakeAudioService
from fastapi import FastAPI
from starlette.types import Message
from starlette.websockets import WebSocketDisconnected

from app.core.dispatcher import DispatcherStats
from app.core.events import SensorSource
from app.core.sensor_state import AUDIO_SENSOR_ID


@asynccontextmanager
async def websocket(
    app: FastAPI, *, slow: bool = False, send_error: Exception | None = None
) -> AsyncIterator[asyncio.Queue[Message]]:
    connected = asyncio.Event()
    disconnected = asyncio.Event()
    accepted = asyncio.Event()
    messages: asyncio.Queue[Message] = asyncio.Queue(maxsize=1)

    async def receive() -> Message:
        if not connected.is_set():
            connected.set()
            return {"type": "websocket.connect"}
        await disconnected.wait()
        return {"type": "websocket.disconnect", "code": 1000}

    async def send(message: Message) -> None:
        if message["type"] == "websocket.accept":
            accepted.set()
        else:
            await messages.put(message)
            if message["type"] == "websocket.send":
                if send_error is not None:
                    raise send_error
                if slow:
                    # Simulate a transport stuck sending the first event.
                    await asyncio.Future()

    task = asyncio.create_task(
        app(
            {
                "type": "websocket",
                "path": "/ws/audio",
                "scheme": "ws",
                "headers": [],
                "query_string": b"",
                "subprotocols": [],
            },
            receive,
            send,
        )
    )
    try:
        await asyncio.wait_for(accepted.wait(), 3)
        yield messages
    finally:
        disconnected.set()
        await asyncio.wait_for(task, 3)


@pytest.mark.parametrize("audio_app", [1], indirect=True)
def test_concurrent_sensors_and_slow_websocket(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    async def run() -> None:
        baseline = asyncio.all_tasks()
        async with (
            audio_app.router.lifespan_context(audio_app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=audio_app),
                base_url="http://testserver",
            ) as client,
        ):
            dispatcher = audio_app.state.dispatcher
            fusion = dispatcher.subscribe()
            loop = asyncio.get_running_loop()

            async def produce(source: SensorSource, hz: int, count: int) -> None:
                start = loop.time()
                for index in range(count):
                    await asyncio.sleep(max(0, start + index / hz - loop.time()))
                    if source is SensorSource.AUDIO:
                        fake_audio.send(str(index))
                    else:
                        dispatcher.publish(
                            source, source.value, (index,), occurred_at=perf_counter()
                        )

            async def observe(
                fast: asyncio.Queue[Message], slow: asyncio.Queue[Message]
            ) -> None:
                for index in range(3):
                    message = await fast.get()
                    if index == 0:
                        assert await slow.get() == message
                    event = json.loads(message["text"])
                    assert event["source"] == "audio" and event["event_id"] == str(
                        index
                    )
                    assert (await client.get("/health")).json() == {"status": "ok"}
                    assert (await client.get("/audio/latest")).json()[
                        "event_id"
                    ] == str(index)

            async with (
                websocket(audio_app, slow=True) as slow,
                websocket(audio_app) as fast,
            ):
                async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                    tasks.create_task(produce(SensorSource.AUDIO, 2, 3))
                    tasks.create_task(produce(SensorSource.VISION, 30, 36))
                    tasks.create_task(produce(SensorSource.IMU, 100, 120))
                    tasks.create_task(observe(fast, slow))

                assert fusion.stats.pending == fusion.stats.capacity == 3
                async with asyncio.timeout(3):
                    retained_events = [await fusion.get() for _ in range(3)]
                retained = {event.source: event for event in retained_events}
                assert retained[SensorSource.AUDIO].event_id == "2"
                assert retained[SensorSource.VISION].payload == (35,)
                assert retained[SensorSource.IMU].payload == (119,)
                assert fusion.stats.dropped == 156
                assert dispatcher.stats == DispatcherStats(159, 165, 157, 3)
                store = audio_app.state.sensor_store
                assert store.get(SensorSource.VISION, "vision").events_published == 36
                assert store.get(SensorSource.IMU, "imu").events_published == 120
                assert (
                    store.get(SensorSource.AUDIO, AUDIO_SENSOR_ID).events_dropped == 3
                )
                assert (await client.get("/audio/status")).json()["events_dropped"] == 3
            dispatcher.unsubscribe(fusion.id)
            assert dispatcher.stats.subscribers == 0
        assert asyncio.all_tasks() == baseline

    asyncio.run(run())


def test_dispatcher_close_ends_idle_websocket(audio_app: FastAPI) -> None:
    async def run() -> None:
        async with audio_app.router.lifespan_context(audio_app):
            dispatcher = audio_app.state.dispatcher
            async with websocket(audio_app) as messages:
                dispatcher.close()
                message = await asyncio.wait_for(messages.get(), 3)
                assert message["type"] == "websocket.close" and message["code"] == 1012
            assert dispatcher.stats.subscribers == 0

    asyncio.run(run())


def test_websocket_send_after_peer_close_releases_subscription(
    audio_app: FastAPI, fake_audio: FakeAudioService
) -> None:
    async def run() -> None:
        async with audio_app.router.lifespan_context(audio_app):
            async with websocket(
                audio_app, send_error=WebSocketDisconnected("peer closed")
            ) as messages:
                fake_audio.send("late")
                message = await asyncio.wait_for(messages.get(), 3)
                assert message["type"] == "websocket.send"
            assert audio_app.state.dispatcher.stats.subscribers == 0

    asyncio.run(run())
