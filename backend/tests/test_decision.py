import logging

import pytest

from app.config import DecisionConfig
from app.core.events import SensorSource
from app.decision.service import DecisionService
from app.fusion.models import FusionResult


@pytest.fixture
def result() -> FusionResult:
    return FusionResult(
        event_id="event-1",
        occurred_at=10.0,
        sources=(SensorSource.AUDIO,),
        turn_score=0.7,
        is_turn_candidate=True,
        is_valid=True,
        is_backchannel=False,
        is_filler=False,
    )


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("is_valid", False, "invalid"),
        ("is_turn_candidate", False, "not_turn_candidate"),
        ("is_backchannel", True, "backchannel"),
        ("is_filler", True, "filler"),
        ("turn_score", 0.699, "below_threshold"),
    ],
)
def test_reject_disqualified_events(
    result: FusionResult,
    field: str,
    value: bool | float,
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    decision = DecisionService(DecisionConfig(), "hat-01")
    with caplog.at_level(logging.INFO, logger="app.decision"):
        assert decision.decide(result.model_copy(update={field: value})) is None
    assert f"reason={reason}" in caplog.text


def test_cooldown_and_deduplication_start_at_generation(result: FusionResult) -> None:
    now = 10.0
    decision = DecisionService(DecisionConfig(cooldown_ms=3000), "hat-01", lambda: now)
    command = decision.decide(result)
    assert command is not None
    assert command.hat_id == "hat-01" and command.action == "activate"

    now = 12.999
    second = result.model_copy(update={"event_id": "event-2"})
    assert decision.decide(second) is None
    now = 13.0
    assert decision.decide(result) is None
    second_command = decision.decide(second)
    assert second_command is not None
    assert second_command.command_id != command.command_id


def test_recent_event_history_is_bounded(result: FusionResult) -> None:
    decision = DecisionService(DecisionConfig(cooldown_ms=0), "hat-01")
    for index in range(1025):
        assert decision.decide(result.model_copy(update={"event_id": str(index)}))

    assert decision.decide(result.model_copy(update={"event_id": "1024"})) is None
    assert decision.decide(result.model_copy(update={"event_id": "0"})) is not None
