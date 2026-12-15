import logging
from collections.abc import Callable
from time import perf_counter
from uuid import uuid4

from app.config import DecisionConfig
from app.core.models import ControlCommand
from app.fusion.models import FusionResult

logger = logging.getLogger("app.decision")
_RECENT_COMMANDS = 1024


class DecisionService:
    def __init__(
        self,
        config: DecisionConfig,
        hat_id: str,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        self._hat_id = hat_id
        self._threshold = config.turn_score_threshold
        self._cooldown_s = config.cooldown_ms / 1000
        self._clock = clock
        self._next_activation_at = float("-inf")
        self._processed_events: dict[str, None] = {}

    def decide(self, result: FusionResult) -> ControlCommand | None:
        now = self._clock()
        reason = self._rejection_reason(result, now)
        if reason is not None:
            logger.info(
                "Control rejected event_id=%s hat_id=%s reason=%s",
                result.event_id,
                self._hat_id,
                reason,
            )
            return None

        command = ControlCommand(command_id=uuid4().hex, hat_id=self._hat_id)
        self._next_activation_at = now + self._cooldown_s
        self._processed_events[result.event_id] = None
        if len(self._processed_events) > _RECENT_COMMANDS:
            del self._processed_events[next(iter(self._processed_events))]

        logger.info(
            "Control command generated event_id=%s command_id=%s hat_id=%s",
            result.event_id,
            command.command_id,
            command.hat_id,
        )
        return command

    def _rejection_reason(self, result: FusionResult, now: float) -> str | None:
        if not result.is_valid:
            return "invalid"
        if result.is_backchannel:
            return "backchannel"
        if result.is_filler:
            return "filler"
        if not result.is_turn_candidate:
            return "not_turn_candidate"
        if result.turn_score < self._threshold:
            return "below_threshold"
        if result.event_id in self._processed_events:
            return "duplicate"
        if now < self._next_activation_at:
            return "cooldown"
        return None
