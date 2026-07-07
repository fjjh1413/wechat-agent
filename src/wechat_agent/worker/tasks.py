import asyncio
from dataclasses import dataclass
from typing import Any

from celery import Task
from sqlalchemy.orm import Session

from wechat_agent.agent.dependencies import get_article_generator
from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.agent.workflow import (
    ArticleWorkflowRunner,
    JobWorkflowConflictError,
    WorkflowArticleGenerator,
    WorkflowPublisher,
    WorkflowResearchService,
)
from wechat_agent.config import Settings, get_settings
from wechat_agent.domain import JobRunRequest
from wechat_agent.persistence.database import create_db_engine, create_session_factory
from wechat_agent.research.dependencies import get_research_service
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.research.service import ResearchConfigurationError
from wechat_agent.wechat.client import WeChatAPIError
from wechat_agent.wechat.publisher import WeChatPublisher
from wechat_agent.worker.celery_app import celery_app

RETRIABLE_WORKER_ERRORS = (ArticleGenerationError, ResearchProviderError, WeChatAPIError)


@dataclass(frozen=True)
class WorkerServices:
    research_service: WorkflowResearchService
    article_generator: WorkflowArticleGenerator
    publisher: WorkflowPublisher | None


def build_worker_services(settings: Settings, session: Session) -> WorkerServices:
    del session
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
    return WorkerServices(
        research_service=get_research_service(settings),
        article_generator=get_article_generator(settings),
        publisher=publisher,
    )


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="wechat_agent.run_job",
    max_retries=3,
    retry_backoff=True,
    retry_jitter=True,
)
def run_job_task(self: Task, job_id: str, request_payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    self.max_retries = settings.celery_worker_max_retries
    request = JobRunRequest.model_validate(request_payload)
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        services = build_worker_services(settings, session)
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=services.research_service,
            article_generator=services.article_generator,
            default_model=settings.default_model,
            default_search_provider=settings.default_search_provider,
            default_author=settings.default_author,
            human_review_required=settings.human_review_required,
            publisher=services.publisher,
        )
        try:
            result = asyncio.run(runner.run_job(job_id, request))
        except RETRIABLE_WORKER_ERRORS as exc:
            if _should_retry(self):
                session.rollback()
                raise self.retry(exc=exc) from exc
            session.commit()
            raise
        except (JobWorkflowConflictError, ResearchConfigurationError):
            session.commit()
            raise
        except Exception:
            session.commit()
            raise
        session.commit()

    return {
        "job_id": result.job.id,
        "status": result.job.status.value,
        "article_id": result.article_id,
        "source_count": result.source_count,
        "model": result.model,
        "draft_media_id": result.draft_media_id,
        "publish_id": result.publish_id,
    }


def _should_retry(task: Task) -> bool:
    max_retries = task.max_retries
    if max_retries is None:
        return True
    return int(task.request.retries) < int(max_retries)
