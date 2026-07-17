from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleDraftGenerator, OpenAICompatibleLLMClient
from wechat_agent.agent.workflow import ArticleWorkflowRunner
from wechat_agent.config import Settings, get_settings, secret_value
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.research.dependencies import get_research_service
from wechat_agent.research.service import ResearchService
from wechat_agent.wechat.publisher import build_wechat_publisher


def get_article_generator(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ArticleDraftGenerator:
    api_base = settings.llm_api_base or settings.litellm_api_base
    api_key = secret_value(settings.llm_api_key) or secret_value(settings.litellm_api_key)
    llm_client = OpenAICompatibleLLMClient(api_base=api_base, api_key=api_key)
    return ArticleDraftGenerator(llm_client)


def get_article_workflow_runner(
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    generator: Annotated[ArticleDraftGenerator, Depends(get_article_generator)],
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ArticleWorkflowRunner:
    publisher = build_wechat_publisher(settings)
    return ArticleWorkflowRunner(
        session=session,
        research_service=research_service,
        article_generator=generator,
        default_model=settings.default_model,
        default_search_provider=settings.default_search_provider,
        default_author=settings.default_author,
        human_review_required=settings.human_review_required,
        publisher=publisher,
    )
