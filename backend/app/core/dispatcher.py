import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from app.core.events import SensorEvent, SensorSource
from app.core.sensor_state import SensorStateStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SubscriptionStats:
    capacity: int
    pending: int
    delivered: int
    dropped: int
    last_delay_ms: float | None


class Subscription:
    def __init__(self, sources: set[SensorSource] | None, queue_size: int) -> None:
        self.id = uuid4().hex
        self.sources = frozenset(sources) if sources is not None else None
        self._queues: dict[SensorSource, deque[SensorEvent[object]]] = {
            source: deque(maxlen=queue_size)
            for source in (SensorSource if self.sources is None else self.sources)
        }
        self._capacity = len(self._queues) * queue_size
        self._ready_sources: deque[SensorSource] = deque()
        self._ready = asyncio.Event()
        self._closed = asyncio.Event()
        self._delivered = self._dropped = 0
        self._last_delay_ms: float | None = None

    @property
    def stats(self) -> SubscriptionStats:
        return SubscriptionStats(
            self._capacity,
            sum(len(queue) for queue in self._queues.values()),
            self._delivered,
            self._dropped,
            self._last_delay_ms,
        )

    async def get(self) -> SensorEvent[object]:
        while not self._ready_sources:
            if self._closed.is_set():
                raise asyncio.QueueShutDown
            await self._ready.wait()

        source = self._ready_sources.popleft()
        queue = self._queues[source]
        event = queue.popleft()
        if queue:
            self._ready_sources.append(source)
        if not self._ready_sources:
            self._ready.clear()
        self._last_delay_ms = (perf_counter() - event.published_at) * 1000
        return event

    async def wait_closed(self) -> None:
        await self._closed.wait()

    def _deliver(self, event: SensorEvent[object]) -> SensorEvent[object] | None:
        queue = self._queues[event.source]
        if not queue:
            self._ready_sources.append(event.source)
            self._ready.set()
        dropped = None
        if len(queue) == queue.maxlen:
            dropped = queue[0]
            self._dropped += 1
        queue.append(event)
        self._delivered += 1
        return dropped

    def _close(self) -> None:
        self._queues.clear()
        self._ready_sources.clear()
        self._closed.set()
        self._ready.set()


@dataclass(frozen=True, slots=True)
class DispatcherStats:
    published: int
    delivered: int
    dropped: int
    subscribers: int


class EventDispatcher:
    """Publish and subscribe on the owning event loop only."""

    def __init__(self, state_store: SensorStateStore, queue_size: int) -> None:
        if queue_size < 1:
            raise ValueError("Subscriber queue size must be positive")
        self._state_store = state_store
        self._queue_size = queue_size
        self._subscriptions: dict[str, Subscription] = {}
        self._accepting = True
        self._published = self._delivered = self._dropped = 0

    @property
    def accepting(self) -> bool:
        return self._accepting

    @property
    def stats(self) -> DispatcherStats:
        return DispatcherStats(
            self._published, self._delivered, self._dropped, len(self._subscriptions)
        )

    def publish[T](
        self,
        source: SensorSource,
        sensor_id: str,
        payload: T,
        *,
        occurred_at: float,
        event_id: str | None = None,
    ) -> SensorEvent[T] | None:
        if not self._accepting:
            return None
        event = SensorEvent(
            event_id if event_id is not None else uuid4().hex,
            source,
            sensor_id,
            occurred_at,
            perf_counter(),
            payload,
        )
        self._state_store.record(event)
        self._published += 1
        for subscription in self._subscriptions.values():
            if subscription.sources is None or source in subscription.sources:
                dropped = subscription._deliver(event)
                self._delivered += 1
                if dropped is not None:
                    self._dropped += 1
                    self._state_store.record_delivery_drop(dropped)
        return event

    def subscribe(self, sources: set[SensorSource] | None = None) -> Subscription:
        if not self._accepting:
            raise RuntimeError("Event dispatcher is shutting down")
        subscription = Subscription(sources, self._queue_size)
        self._subscriptions[subscription.id] = subscription
        return subscription

    def unsubscribe(self, subscription_id: str) -> None:
        subscription = self._subscriptions.pop(subscription_id, None)
        if subscription is not None:
            logger.debug(
                "Subscription %s closed: %s", subscription.id, subscription.stats
            )
            subscription._close()

    def stop_accepting(self) -> None:
        self._accepting = False

    def close(self) -> None:
        self.stop_accepting()
        for subscription_id in tuple(self._subscriptions):
            self.unsubscribe(subscription_id)
        logger.info("Event dispatcher stopped: %s", self.stats)
