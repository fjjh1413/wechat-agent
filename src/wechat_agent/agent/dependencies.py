from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleDraftGenerator, LiteLLMClient
from wechat_agent.agent.workflow import ArticleWorkflowRunner
from wechat_agent.config import Settings, get_settings
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.research.dependencies import get_research_service
from wechat_agent.research.service import ResearchService
from wechat_agent.wechat.publisher import WeChatPublisher


def get_article_generator(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ArticleDraftGenerator:
    api_key = settings.litellm_api_key.get_secret_value() if settings.litellm_api_key else None
    llm_client = LiteLLMClient(api_base=settings.litellm_api_base, api_key=api_key)
    return ArticleDraftGenerator(llm_client)


def get_article_workflow_runner(
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    generator: Annotated[ArticleDraftGenerator, Depends(get_article_generator)],
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ArticleWorkflowRunner:
    app_secret = (
        settings.wechat_app_secret.get_secret_value() if settings.wechat_app_secret else None
    )
    publisher = (
        WeChatPublisher(
            app_id=settings.wechat_app_id,
            app_secret=app_secret,
            base_url=settings.wechat_api_base_url,
        )
        if settings.wechat_app_id and app_secret
        else None
    )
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
