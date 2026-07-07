from functools import lru_cache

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

    wechat_app_id: str | None = None
    wechat_app_secret: SecretStr | None = None
    wechat_api_base_url: str = "https://api.weixin.qq.com"
    default_author: str | None = None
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
