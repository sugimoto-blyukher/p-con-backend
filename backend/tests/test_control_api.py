import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from starlette.types import Message

from app.api.dependencies import get_control_transport
from app.core.models import ControlCommand
from app.main import create_app
from app.transport.websocket import ControlTransport


@pytest.fixture
def control_app(tmp_path: Path, speaker: Mock) -> FastAPI:
    path = tmp_path / "control.toml"
    path.write_text("[control]\nenabled = true\n", encoding="utf-8")
    return create_app(path)


@asynccontextmanager
async def control_socket(
    app: FastAPI,
    hat_id: str,
    *,
    close_code: int | None = None,
    close_gate: asyncio.Event | None = None,
    send_gate: asyncio.Event | None = None,
    send_error: OSError | None = None,
) -> AsyncIterator[asyncio.Queue[Message]]:
    incoming: asyncio.Queue[Message] = asyncio.Queue()
    outgoing: asyncio.Queue[Message] = asyncio.Queue()
    incoming.put_nowait({"type": "websocket.connect"})

    async def send(message: Message) -> None:
        outgoing.put_nowait(message)
        if message["type"] == "websocket.close" and close_gate is not None:
            await close_gate.wait()
        if message["type"] == "websocket.send":
            if send_gate is not None:
                await send_gate.wait()
            if send_error is not None:
                raise send_error

    task = asyncio.create_task(
        app(
            {
                "type": "websocket",
                "path": f"/ws/control/{hat_id}",
                "scheme": "ws",
                "headers": [],
                "query_string": b"",
                "subprotocols": [],
            },
            incoming.get,
            send,
        )
    )
    try:
        first = await asyncio.wait_for(outgoing.get(), 3)
        if close_code is None:
            assert first["type"] == "websocket.accept"
        else:
            assert first["type"] == "websocket.close" and first["code"] == close_code
        yield outgoing
    finally:
        incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 3)


def enqueue(transport: ControlTransport, hat_id: str, command_id: str) -> None:
    transport.enqueue(command_id, ControlCommand(command_id=command_id, hat_id=hat_id))


def test_control_disabled_by_default(default_config_path: Path) -> None:
    app = create_app(default_config_path)

    async def run() -> None:
        async with (
            app.router.lifespan_context(app),
            control_socket(app, "hat-01", close_code=1008),
        ):
            assert app.state.dispatcher.stats.subscribers == 0

    asyncio.run(run())


def test_invalid_hat_id_rejected(control_app: FastAPI) -> None:
    async def run() -> None:
        async with (
            control_app.router.lifespan_context(control_app),
            control_socket(control_app, "hat id", close_code=1008),
        ):
            assert control_app.state.hat_store.list_all() == []

    asyncio.run(run())


def test_control_route_uses_injected_transport(control_app: FastAPI) -> None:
    assert control_app.state.control_transport is None

    async def disable_transport() -> None:
        return None

    control_app.dependency_overrides[get_control_transport] = disable_transport

    async def run() -> None:
        async with control_app.router.lifespan_context(control_app):
            assert isinstance(control_app.state.control_transport, ControlTransport)
            async with control_socket(control_app, "hat-01", close_code=1008):
                assert control_app.state.hat_store.list_all() == []

    asyncio.run(run())


def test_targeted_delivery_and_reconnect(control_app: FastAPI) -> None:
    async def run() -> None:
        async with asyncio.timeout(5), control_app.router.lifespan_context(control_app):
            transport = control_app.state.control_transport
            store = control_app.state.hat_store
            async with control_socket(control_app, "hat-02") as other:
                async with control_socket(control_app, "hat-01") as target:
                    assert store.get("hat-01").connected
                    enqueue(transport, "hat-01", "first")
                    assert json.loads((await target.get())["text"]) == {
                        "command_id": "first",
                        "hat_id": "hat-01",
                        "action": "activate",
                    }
                    assert other.empty()

                assert store.get("hat-01") is None
                enqueue(transport, "hat-01", "offline")
                async with control_socket(control_app, "hat-01") as reconnected:
                    enqueue(transport, "hat-02", "to-other")
                    enqueue(transport, "hat-01", "fresh")
                    assert json.loads((await other.get())["text"])["command_id"] == (
                        "to-other"
                    )
                    assert (
                        json.loads((await reconnected.get())["text"])["command_id"]
                        == "fresh"
                    )
            assert store.list_all() == []

    asyncio.run(run())


def test_duplicate_id_replaces_connection(control_app: FastAPI) -> None:
    async def run() -> None:
        async with asyncio.timeout(5), control_app.router.lifespan_context(control_app):
            transport = control_app.state.control_transport
            async with (
                control_socket(control_app, "hat-01") as previous,
                control_socket(control_app, "hat-01") as replacement,
            ):
                assert await previous.get() == {
                    "type": "websocket.close",
                    "code": 4001,
                    "reason": "",
                }
                assert control_app.state.hat_store.get("hat-01").connected
                enqueue(transport, "hat-01", "new")
                assert json.loads((await replacement.get())["text"])["command_id"] == (
                    "new"
                )

    asyncio.run(run())


def test_slow_connection_is_bounded_and_isolated(control_app: FastAPI) -> None:
    async def run() -> None:
        async with asyncio.timeout(5), control_app.router.lifespan_context(control_app):
            transport = control_app.state.control_transport
            gate = asyncio.Event()
            async with (
                control_socket(control_app, "hat-slow", send_gate=gate) as slow,
                control_socket(control_app, "hat-fast") as fast,
            ):
                enqueue(transport, "hat-slow", "inflight")
                assert (
                    json.loads((await slow.get())["text"])["command_id"] == "inflight"
                )
                enqueue(transport, "hat-slow", "stale")
                enqueue(transport, "hat-slow", "latest")
                enqueue(transport, "hat-fast", "independent")
                assert (
                    json.loads((await fast.get())["text"])["command_id"]
                    == "independent"
                )
                assert slow.empty()
                gate.set()
                assert json.loads((await slow.get())["text"])["command_id"] == "latest"

    asyncio.run(run())


def test_failed_send_removes_device(control_app: FastAPI) -> None:
    async def run() -> None:
        async with asyncio.timeout(5), control_app.router.lifespan_context(control_app):
            async with control_socket(
                control_app, "hat-01", send_error=OSError("connection lost")
            ) as messages:
                enqueue(control_app.state.control_transport, "hat-01", "failed")
                assert (await messages.get())["type"] == "websocket.send"
            assert control_app.state.hat_store.get("hat-01") is None

    asyncio.run(run())


def test_shutdown_closes_idle_connection(control_app: FastAPI) -> None:
    async def run() -> None:
        async with asyncio.timeout(5), AsyncExitStack() as sockets:
            async with control_app.router.lifespan_context(control_app):
                messages = await sockets.enter_async_context(
                    control_socket(control_app, "hat-01")
                )
            assert control_app.state.hat_store.list_all() == []
            assert messages.get_nowait()["code"] == 1012

            async with (
                control_app.router.lifespan_context(control_app),
                control_socket(control_app, "hat-01") as reconnected,
            ):
                enqueue(control_app.state.control_transport, "hat-01", "fresh")
                assert (
                    json.loads((await reconnected.get())["text"])["command_id"]
                    == "fresh"
                )

    asyncio.run(run())


def test_shutdown_waits_for_replaced_connection(control_app: FastAPI) -> None:
    async def run() -> None:
        async with (
            asyncio.timeout(5),
            AsyncExitStack() as sockets,
            AsyncExitStack() as running,
        ):
            await running.enter_async_context(
                control_app.router.lifespan_context(control_app)
            )
            close_gate = asyncio.Event()
            previous = await sockets.enter_async_context(
                control_socket(control_app, "hat-01", close_gate=close_gate)
            )
            replacement = await sockets.enter_async_context(
                control_socket(control_app, "hat-01")
            )
            assert (await previous.get())["code"] == 4001

            shutting_down = asyncio.create_task(running.aclose())
            try:
                assert (await replacement.get())["code"] == 1012
                assert not shutting_down.done()
            finally:
                close_gate.set()
                await shutting_down
            assert control_app.state.hat_store.list_all() == []

    asyncio.run(run())
