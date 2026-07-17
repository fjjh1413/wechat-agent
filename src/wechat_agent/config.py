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
    api_auth_enabled: bool = True
    api_auth_keys: SecretStr | None = None
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    celery_task_default_queue: str = "wechat-agent"
    celery_task_always_eager: bool = False
    celery_task_eager_propagates: bool = False
    celery_task_store_eager_result: bool = False
    celery_worker_max_retries: int = 3
    security_headers_enabled: bool = True
    security_hsts_enabled: bool = False
    api_rate_limit_enabled: bool = True
    api_rate_limit_requests: int = Field(default=120, ge=1, le=100_000)
    api_rate_limit_window_seconds: int = Field(default=60, ge=1, le=86_400)

    wechat_app_id: str | None = None
    wechat_app_secret: SecretStr | None = None
    wechat_api_base_url: str = "https://api.weixin.qq.com"
    wechat_article_content_format: Literal["html", "markdown"] = "html"
    wechat_article_image_base_dir: str | None = None
    wechat_cover_image_path: str | None = None
    wechat_browser_fallback_enabled: bool = False
    wechat_browser_cdp_url: str = "http://127.0.0.1:9222"
    wechat_browser_editor_url: str = (
        "https://mp.weixin.qq.com/cgi-bin/appmsg?t=media/appmsg_edit&action=edit&type=10&lang=zh_CN"
    )
    wechat_browser_allow_save: bool = False
    wechat_browser_timeout_ms: int = Field(default=30_000, ge=1_000, le=120_000)
    wechat_browser_screenshot_dir: str | None = "artifacts/wechat-browser"
    default_author: str | None = None
    default_thumb_media_id: str = "cover-media-id"
    human_review_required: bool = True

    default_model: str = "openai/gpt-5-mini"
    llm_api_base: str | None = None
    llm_api_key: SecretStr | None = Field(default=None)
    litellm_api_base: str | None = None
    litellm_api_key: SecretStr | None = Field(default=None)

    default_search_provider: str = "tavily"
    tavily_api_base_url: str = "https://api.tavily.com"
    tavily_api_key: SecretStr | None = None
    firecrawl_api_base_url: str = "https://api.firecrawl.dev"
    firecrawl_api_key: SecretStr | None = None
    exa_api_base_url: str = "https://api.exa.ai"
    exa_api_key: SecretStr | None = None


def secret_value(secret: SecretStr | None) -> str | None:
    if secret is None:
        return None
    value = secret.get_secret_value().strip()
    return value or None


def secret_csv_values(secret: SecretStr | None) -> list[str]:
    value = secret_value(secret)
    if value is None:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
