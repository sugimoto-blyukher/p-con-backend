import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.router import router
from app.config import DEFAULT_CONFIG_PATH, AppConfig, load_config
from app.core.lifecycle import initialize_sensor_runtime, lifespan
from app.core.state import HatStateStore

logger = logging.getLogger("app")


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled exception during %s", request.method, exc_info=exc)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def _build_app(config: AppConfig) -> FastAPI:
    logging.basicConfig()
    logger.setLevel(config.logging.level)

    application = FastAPI(lifespan=lifespan)
    application.state.config = config
    application.state.audio_service = None
    application.state.control_transport = None
    application.state.hat_store = HatStateStore()
    initialize_sensor_runtime(application)
    application.include_router(router)
    application.add_exception_handler(Exception, handle_unexpected_error)
    return application


def create_app(config_path: Path | None = None) -> FastAPI:
    path = DEFAULT_CONFIG_PATH if config_path is None else config_path
    application = _build_app(load_config(path))
    logger.info("Loaded configuration from %s", path)
    return application


def __getattr__(name: str) -> FastAPI:
    if name != "app":
        raise AttributeError(name)
    # The existing container copies Python sources only.
    try:
        application = create_app()
    except FileNotFoundError:
        application = _build_app(AppConfig())
        logger.info("Using built-in configuration defaults")
    globals()["app"] = application
    return application


if __name__ == "__main__":
    application = create_app()
    server = application.state.config.server
    uvicorn.run(application, host=server.host, port=server.port, workers=1)
