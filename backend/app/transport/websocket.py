import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

import soundfile as sf
from fastapi import WebSocket
from starlette.websockets import (
    WebSocketDisconnect,
    WebSocketDisconnected,
    WebSocketState,
)

from app.core.models import ControlCommand
from app.core.state import HatStateStore

logger = logging.getLogger("app.control")
_ALERT_SOUND = Path(__file__).with_name("picon.mp3")
_IO_TIMEOUT_S = 2
_PEER_CLOSED = (WebSocketDisconnect, WebSocketDisconnected, OSError)


class _ControlConnection:
    def __init__(self) -> None:
        self.pending: asyncio.Queue[tuple[str, ControlCommand]] = asyncio.Queue(
            maxsize=1
        )
        self.closed = asyncio.Event()
        self.close_code = 1000

    def close(self, code: int) -> None:
        if not self.closed.is_set():
            self.close_code = code
            self.pending.shutdown(immediate=True)
            self.closed.set()


async def _wait_for_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


async def _send_commands(websocket: WebSocket, connection: _ControlConnection) -> None:
    with suppress(asyncio.QueueShutDown):
        while True:
            event_id, command = await connection.pending.get()
            try:
                playSound(_ALERT_SOUND)
            except Exception:
                # Audio output is optional for delivering the control command.
                logger.exception("Alert playback failed event_id=%s", event_id)
            else:
                print("音源を再生しました")
            try:
                async with asyncio.timeout(_IO_TIMEOUT_S):
                    await websocket.send_text(command.model_dump_json())
            except (*_PEER_CLOSED, TimeoutError) as error:
                logger.warning(
                    "Control send failed event_id=%s command_id=%s hat_id=%s error=%s",
                    event_id,
                    command.command_id,
                    command.hat_id,
                    type(error).__name__,
                )
                connection.close(1011)
                return
            except asyncio.CancelledError:
                logger.info(
                    "Control send stopped event_id=%s command_id=%s hat_id=%s",
                    event_id,
                    command.command_id,
                    command.hat_id,
                )
                raise
            logger.info(
                "Control sent to WebSocket event_id=%s command_id=%s hat_id=%s",
                event_id,
                command.command_id,
                command.hat_id,
            )


def playSound(sound: str | Path) -> None:
    import sounddevice as sd

    sd.stop()  # 再生中の音声があれば停止
    # 再生したい音声ファイル
    data, samplerate = sf.read(sound, dtype="float32")

    # Windows の「既定の出力デバイス（Bluetoothスピーカー）」から再生
    sd.play(data, samplerate)
    return


class ControlTransport:
    def __init__(self, hat_store: HatStateStore) -> None:
        self._hat_store = hat_store
        self._connections: dict[str, _ControlConnection] = {}
        self._serve_tasks: set[asyncio.Task[None]] = set()
        self._accepting = True

    def enqueue(self, event_id: str, command: ControlCommand) -> None:
        connection = self._connections.get(command.hat_id)
        if connection is None or connection.closed.is_set():
            logger.info(
                "Control discarded event_id=%s command_id=%s hat_id=%s "
                "reason=not_connected",
                event_id,
                command.command_id,
                command.hat_id,
            )
            return

        if connection.pending.full():
            dropped_event_id, dropped_command = connection.pending.get_nowait()
            logger.warning(
                "Control discarded event_id=%s command_id=%s hat_id=%s "
                "reason=newer_command",
                dropped_event_id,
                dropped_command.command_id,
                dropped_command.hat_id,
            )
        connection.pending.put_nowait((event_id, command))

    async def serve(self, websocket: WebSocket, hat_id: str) -> None:
        if not self._accepting:
            await websocket.close(code=1012)
            return

        task = asyncio.current_task()
        assert task is not None
        self._serve_tasks.add(task)
        try:
            await self._serve_connection(websocket, hat_id)
        finally:
            self._serve_tasks.discard(task)

    async def _serve_connection(self, websocket: WebSocket, hat_id: str) -> None:
        connection = _ControlConnection()
        tasks: tuple[asyncio.Task[None] | asyncio.Task[bool], ...] = ()
        try:
            async with asyncio.timeout(_IO_TIMEOUT_S):
                await websocket.accept()
            if not self._accepting:
                connection.close(1012)
                return
            previous = self._connections.get(hat_id)
            if previous is not None:
                previous.close(4001)
                logger.info("Replaced control WebSocket hat_id=%r", hat_id)
            self._connections[hat_id] = connection
            state = self._hat_store.register(hat_id)
            state.connected = True
            state.last_seen_at = datetime.now(UTC)
            self._hat_store.update(state)
            logger.info("Control WebSocket connected hat_id=%r", hat_id)

            tasks = (
                asyncio.create_task(_send_commands(websocket, connection)),
                asyncio.create_task(_wait_for_disconnect(websocket)),
                asyncio.create_task(connection.closed.wait()),
            )
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (*_PEER_CLOSED, TimeoutError) as error:
            logger.info("Control connection ended hat_id=%r error=%s", hat_id, error)
        finally:
            if self._connections.get(hat_id) is connection:
                del self._connections[hat_id]
                self._hat_store.remove(hat_id)
            connection.close(1000)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if (
                websocket.application_state is WebSocketState.CONNECTED
                and websocket.client_state is not WebSocketState.DISCONNECTED
            ):
                with suppress(*_PEER_CLOSED, TimeoutError):
                    async with asyncio.timeout(_IO_TIMEOUT_S):
                        await websocket.close(code=connection.close_code)
            logger.info("Control WebSocket disconnected hat_id=%r", hat_id)

    def close(self) -> None:
        self._accepting = False
        for connection in self._connections.values():
            connection.close(1012)

    async def aclose(self) -> None:
        self.close()
        if not self._serve_tasks:
            return

        _, pending = await asyncio.wait(self._serve_tasks, timeout=2 * _IO_TIMEOUT_S)
        if pending:
            logger.warning(
                "Cancelling %d control connections during shutdown", len(pending)
            )
            # A delayed handler must not remove state belonging to the next lifespan.
            for hat_id in self._connections:
                self._hat_store.remove(hat_id)
            self._connections.clear()
            for task in pending:
                task.cancel()
            await asyncio.wait(pending, timeout=_IO_TIMEOUT_S)
