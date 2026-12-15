import logging

from pydantic import ValidationError

from app.core.events import SensorEvent, SensorSource
from app.fusion.models import FusionResult
from audio.models import AudioEvent

logger = logging.getLogger("app.fusion")


def fuse_audio(event: SensorEvent[object]) -> FusionResult | None:
    logger.debug(
        "Received sensor event event_id=%s source=%s", event.event_id, event.source
    )
    audio = event.payload
    if event.source is not SensorSource.AUDIO or not isinstance(audio, AudioEvent):
        logger.warning("Ignored unexpected sensor event event_id=%s", event.event_id)
        return None

    try:
        result = FusionResult(
            event_id=event.event_id,
            occurred_at=event.occurred_at,
            sources=(event.source,),
            turn_score=audio.turn_score,
            is_turn_candidate=audio.is_turn_candidate,
            is_valid=audio.is_valid,
            is_backchannel=audio.is_backchannel,
            is_filler=audio.is_filler,
        )
    except ValidationError as error:
        logger.warning(
            "Ignored invalid audio event event_id=%s fields=%s",
            event.event_id,
            [issue["loc"] for issue in error.errors(include_input=False)],
        )
        return None

    logger.debug(
        "Fused sensor event event_id=%s sources=%s", result.event_id, result.sources
    )
    return result
