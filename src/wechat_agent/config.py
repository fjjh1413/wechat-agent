from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "WeChat Publisher Agent"
    environment: str = "local"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://wechat_agent:wechat_agent@localhost:5432/wechat_agent"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    celery_task_default_queue: str = "wechat-agent"
    celery_task_always_eager: bool = False
    celery_task_eager_propagates: bool = False
    celery_task_store_eager_result: bool = False
    celery_worker_max_retries: int = 3

    wechat_app_id: str | None = None
    wechat_app_secret: SecretStr | None = None
    wechat_api_base_url: str = "https://api.weixin.qq.com"
    wechat_article_content_format: Literal["html", "markdown"] = "html"
    wechat_article_image_base_dir: str | None = None
    wechat_cover_image_path: str | None = None
    default_author: str | None = None
    default_thumb_media_id: str = "cover-media-id"
    human_review_required: bool = True

    default_model: str = "openai/gpt-5-mini"
    litellm_api_base: str | None = None
    litellm_api_key: SecretStr | None = Field(default=None)

    default_search_provider: str = "tavily"
    tavily_api_base_url: str = "https://api.tavily.com"
    tavily_api_key: SecretStr | None = None
    firecrawl_api_base_url: str = "https://api.firecrawl.dev"
    firecrawl_api_key: SecretStr | None = None
    exa_api_base_url: str = "https://api.exa.ai"
    exa_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
