from typing import Annotated

from fastapi import Depends
from pydantic import SecretStr

from wechat_agent.config import Settings, get_settings
from wechat_agent.research.providers import (
    ExaSearchProvider,
    FirecrawlSearchProvider,
    ResearchProvider,
    TavilySearchProvider,
)
from wechat_agent.research.service import ResearchService


def get_research_service(settings: Annotated[Settings, Depends(get_settings)]) -> ResearchService:
    providers: dict[str, ResearchProvider] = {}
    tavily_api_key = _secret_value(settings.tavily_api_key)
    firecrawl_api_key = _secret_value(settings.firecrawl_api_key)
    exa_api_key = _secret_value(settings.exa_api_key)

    if tavily_api_key is not None:
        providers["tavily"] = TavilySearchProvider(
            api_key=tavily_api_key,
            base_url=settings.tavily_api_base_url,
        )
    if firecrawl_api_key is not None:
        providers["firecrawl"] = FirecrawlSearchProvider(
            api_key=firecrawl_api_key,
            base_url=settings.firecrawl_api_base_url,
        )
    if exa_api_key is not None:
        providers["exa"] = ExaSearchProvider(
            api_key=exa_api_key,
            base_url=settings.exa_api_base_url,
        )
    return ResearchService(providers)


def _secret_value(secret: SecretStr | None) -> str | None:
    if secret is None:
        return None
    value = secret.get_secret_value().strip()
    return value or None
