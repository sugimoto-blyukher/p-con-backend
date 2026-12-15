import asyncio
from importlib.metadata import packages_distributions

import cv2
import httpx
import mediapipe

from app.main import app


def test_vision_dependencies() -> None:
    assert cv2.__version__
    assert mediapipe.__version__
    assert packages_distributions()["cv2"] == ["opencv-contrib-python"]


def test_health() -> None:
    async def request_health() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.get("/health")

    response = asyncio.run(request_health())
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
