from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket

from app.api.dependencies import get_control_transport
from app.core.models import HatId
from app.transport.websocket import ControlTransport

router = APIRouter()


@router.websocket("/ws/control/{hat_id}")
async def stream_control(
    websocket: WebSocket,
    hat_id: HatId,
    transport: Annotated[ControlTransport | None, Depends(get_control_transport)],
) -> None:
    if transport is None:
        await websocket.close(code=1008)
        return
    await transport.serve(websocket, hat_id)
