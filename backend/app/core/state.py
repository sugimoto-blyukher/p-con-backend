import logging

from app.core.models import HatState

logger = logging.getLogger(__name__)


class HatStateStore:
    def __init__(self) -> None:
        self._states: dict[str, HatState] = {}

    def register(self, hat_id: str) -> HatState:
        state = self._states.get(hat_id)
        if state is None:
            state = HatState(hat_id=hat_id)
            self._states[hat_id] = state
            logger.info("Registered hat %r", hat_id)
        return state.model_copy()

    def get(self, hat_id: str) -> HatState | None:
        state = self._states.get(hat_id)
        return state.model_copy() if state is not None else None

    def update(self, state: HatState) -> HatState:
        if state.hat_id not in self._states:
            logger.warning("Cannot update unregistered hat %r", state.hat_id)
            raise KeyError(state.hat_id)

        stored = HatState.model_validate(state.model_dump())
        self._states[stored.hat_id] = stored
        return stored.model_copy()

    def remove(self, hat_id: str) -> bool:
        if self._states.pop(hat_id, None) is None:
            return False
        logger.info("Removed hat %r", hat_id)
        return True

    def list_all(self) -> list[HatState]:
        return [state.model_copy() for state in self._states.values()]
