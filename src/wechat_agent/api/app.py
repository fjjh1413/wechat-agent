from fastapi import FastAPI

from wechat_agent.api.routes import public_router, router
from wechat_agent.config import Settings, get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    validate_runtime_settings(settings)
    app = FastAPI(title=settings.app_name)
    app.include_router(public_router)
    app.include_router(router)
    return app


def validate_runtime_settings(settings: Settings) -> None:
    if settings.environment.lower() not in {"local", "test"} and not settings.api_auth_enabled:
        raise RuntimeError("API auth must be enabled outside local/test environments")
