from typing import Annotated

from fastapi import Depends

from wechat_agent.agent.draft_generator import ArticleDraftGenerator, LiteLLMClient
from wechat_agent.config import Settings, get_settings


def get_article_generator(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ArticleDraftGenerator:
    api_key = settings.litellm_api_key.get_secret_value() if settings.litellm_api_key else None
    llm_client = LiteLLMClient(api_base=settings.litellm_api_base, api_key=api_key)
    return ArticleDraftGenerator(llm_client)
