from fastapi import FastAPI

from wechat_agent.api.routes import router
from wechat_agent.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name)
    app.include_router(router)
    return app
