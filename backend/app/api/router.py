from fastapi import APIRouter

from app.api import audio, control, health

router = APIRouter()
router.include_router(health.router)
router.include_router(audio.router)
router.include_router(control.router)
