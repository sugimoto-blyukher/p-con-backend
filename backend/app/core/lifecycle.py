from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING

from fastapi import FastAPI

from app.config import AppConfig, AudioBridgeConfig
from app.core.dispatcher import EventDispatcher, Subscription
from app.core.events import SensorSource
from app.core.sensor_state import AUDIO_SENSOR_ID, SensorStateStore, SensorStatus
from app.decision.service import DecisionService
from app.fusion.service import fuse_audio
from app.transport.websocket import ControlTransport
from audio.config import AudioConfig

if TYPE_CHECKING:
    from audio.service import AudioService

logger = logging.getLogger("app")
_AUDIO = (SensorSource.AUDIO, AUDIO_SENSOR_ID)


def _create_audio_service(config: AudioConfig) -> AudioService:
    from audio.service import AudioService

    return AudioService(config)


async def _run_audio_operation(operation: Callable[[], None]) -> None:
    # Cancellation must not let a background start race with resource cleanup.
    task = asyncio.create_task(asyncio.to_thread(operation))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


async def _bridge_audio(
    service: AudioService,
    dispatcher: EventDispatcher,
    store: SensorStateStore,
    config: AudioBridgeConfig,
) -> None:
    try:
        while dispatcher.accepting:
            running = service.is_running
            event = None
            for _ in range(config.max_batch_size):
                event = service.poll_event()
                if event is None:
                    break
                dispatcher.publish(
                    *_AUDIO,
                    event,
                    occurred_at=event.speech_end_t,
                    event_id=event.utterance_id,
                )
            store.set_ingress_drops(*_AUDIO, service.event_queue_dropped)
            if not running and event is None:
                logger.error("Audio service stopped unexpectedly")
                store.set_status(
                    *_AUDIO, SensorStatus.ERROR, error="audio_service_stopped"
                )
                return
            await asyncio.sleep(config.poll_interval_ms / 1000)
    except Exception:
        logger.exception("Audio event bridge failed")
        store.set_status(*_AUDIO, SensorStatus.ERROR, error="audio_bridge_failed")


async def _consume_audio_for_control(
    dispatcher: EventDispatcher,
    subscription: Subscription,
    decision: DecisionService | None,
    transport: ControlTransport | None,
) -> None:
    try:
        while True:
            event = await subscription.get()
            try:
                result = fuse_audio(event)
                if result is None or decision is None:
                    continue
                command = decision.decide(result)
                if command is None:
                    continue
                if transport is None:
                    logger.info(
                        "Control discarded event_id=%s command_id=%s hat_id=%s "
                        "reason=control_disabled",
                        result.event_id,
                        command.command_id,
                        command.hat_id,
                    )
                else:
                    transport.enqueue(result.event_id, command)
            except Exception:
                logger.exception(
                    "Audio fusion event failed event_id=%s", event.event_id
                )
    except asyncio.QueueShutDown:
        return
    except Exception:
        logger.exception("Audio fusion subscription failed")
    finally:
        dispatcher.unsubscribe(subscription.id)


def _warn_incomplete_control_config(config: AppConfig) -> None:
    if config.fusion.enabled and not config.audio.enabled:
        logger.warning("Audio fusion has no live input with [audio].enabled = false")
    if config.decision.enabled and not config.fusion.enabled:
        logger.warning("Control decisions require [fusion].enabled = true")
    if config.control.enabled and not config.decision.enabled:
        logger.warning("WebSocket control requires [decision].enabled for commands")
    if config.decision.enabled and not config.control.enabled:
        logger.warning("Generated commands will be discarded with [control] disabled")


def initialize_sensor_runtime(application: FastAPI) -> None:
    config: AppConfig = application.state.config
    store = SensorStateStore()
    store.register(*_AUDIO, enabled=config.audio.enabled)
    if config.audio.enabled:
        store.set_status(*_AUDIO, SensorStatus.STOPPED)
    application.state.sensor_store = store
    application.state.dispatcher = EventDispatcher(
        store, config.dispatcher.subscriber_queue_size
    )


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    if not application.state.dispatcher.accepting:
        initialize_sensor_runtime(application)
    config: AppConfig = application.state.config
    store: SensorStateStore = application.state.sensor_store
    dispatcher: EventDispatcher = application.state.dispatcher

    service = None
    bridge = None
    fusion_subscription = None
    fusion_task = None
    transport = (
        ControlTransport(application.state.hat_store)
        if config.control.enabled
        else None
    )
    application.state.control_transport = transport
    try:
        _warn_incomplete_control_config(config)
        if config.fusion.enabled:
            decision = (
                DecisionService(config.decision, config.control.target_hat_id)
                if config.decision.enabled
                else None
            )
            fusion_subscription = dispatcher.subscribe({SensorSource.AUDIO})
            fusion_task = asyncio.create_task(
                _consume_audio_for_control(
                    dispatcher, fusion_subscription, decision, transport
                ),
                name="audio-fusion",
            )
        if config.audio.enabled:
            service = await asyncio.to_thread(_create_audio_service, config.audio)
            await _run_audio_operation(service.start)
            application.state.audio_service = service
            store.set_status(*_AUDIO, SensorStatus.WAITING)
            bridge = asyncio.create_task(
                _bridge_audio(
                    service, dispatcher, store, config.dispatcher.audio_bridge
                ),
                name="audio-event-bridge",
            )
        logger.info("Application started")
        yield
    finally:
        dispatcher.stop_accepting()
        if transport is not None:
            transport.close()
        if fusion_subscription is not None:
            dispatcher.unsubscribe(fusion_subscription.id)
        try:
            if service is not None:
                await _run_audio_operation(service.stop)
                store.set_ingress_drops(*_AUDIO, service.event_queue_dropped)
                store.set_status(*_AUDIO, SensorStatus.STOPPED)
        except Exception:
            logger.exception("Audio service cleanup failed")
            store.set_status(*_AUDIO, SensorStatus.ERROR, error="audio_cleanup_failed")
            raise
        finally:
            for task in (bridge, fusion_task):
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            dispatcher.close()
            if transport is not None:
                await transport.aclose()
            application.state.audio_service = None
            application.state.control_transport = None
            logger.info("Application stopped")
