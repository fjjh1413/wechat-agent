from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.domain import (
    ArticleDraftRequest,
    JobRunRequest,
    ResearchProviderName,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.models import JobRecord, JobStatus
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    InvalidJobStatusTransition,
    JobRepository,
)
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.research.service import ResearchConfigurationError


class WorkflowStep(StrEnum):
    RESEARCH = "research"
    OUTLINE = "outline"
    DRAFT = "draft"
    FACT_CHECK = "fact_check"
    REVIEW = "review"
    WECHAT_DRAFT = "wechat_draft"
    PUBLISH = "publish"


class ArticleWorkflowState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1)
    sources: list[SourceDocument] = Field(default_factory=list)
    article: WeChatDraftArticle | None = None
    completed_steps: list[WorkflowStep] = Field(default_factory=list)
    human_reviewed: bool = False


def initialize_workflow(topic: str) -> ArticleWorkflowState:
    return ArticleWorkflowState(topic=topic, completed_steps=[WorkflowStep.RESEARCH])


class WorkflowResearchService(Protocol):
    async def research(self, request: ResearchRequest) -> ResearchResponse: ...


class WorkflowArticleGenerator(Protocol):
    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle: ...


class JobWorkflowNotFoundError(LookupError):
    pass


class JobWorkflowConflictError(ValueError):
    pass


class WorkflowConfigurationError(ValueError):
    pass


SUPPORTED_RESEARCH_PROVIDERS: tuple[ResearchProviderName, ...] = ("tavily", "firecrawl", "exa")


@dataclass(frozen=True)
class ArticleWorkflowResult:
    job: JobRecord
    article_id: str
    source_count: int
    model: str


class ArticleWorkflowRunner:
    def __init__(
        self,
        *,
        session: Session,
        research_service: WorkflowResearchService,
        article_generator: WorkflowArticleGenerator,
        default_model: str,
        default_search_provider: str,
        default_author: str | None = None,
    ) -> None:
        self.session = session
        self.research_service = research_service
        self.article_generator = article_generator
        self.default_model = default_model
        self.default_search_provider = default_search_provider
        self.default_author = default_author
        self.jobs = JobRepository(session)
        self.articles = ArticleRepository(session)

    async def run_job(self, job_id: str, request: JobRunRequest) -> ArticleWorkflowResult:
        job = self.jobs.get_job(job_id)
        if job is None:
            raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
        if job.status != JobStatus.CREATED:
            raise JobWorkflowConflictError(
                f"Job {job_id} must be in created status before it can run"
            )

        model = job.model or self.default_model
        author = request.author or self.default_author

        try:
            sources = await self._research_sources(job, request)
            self.jobs.transition_status(job.id, JobStatus.DRAFTING)
            draft_request = ArticleDraftRequest(
                topic=job.topic,
                thumb_media_id=request.thumb_media_id,
                model=model,
                author=author,
                target_audience=request.target_audience,
                style_notes=request.style_notes,
                sources=sources,
            )
            article = await self.article_generator.generate(draft_request, model=model)
            article_record = self.articles.create_article(
                article=article,
                sources=sources,
                job_id=job.id,
            )
            updated_job = self.jobs.transition_status(job.id, JobStatus.REVIEWING)
            if updated_job is None:
                raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
            return ArticleWorkflowResult(
                job=updated_job,
                article_id=article_record.id,
                source_count=len(sources),
                model=model,
            )
        except (
            ArticleGenerationError,
            ResearchConfigurationError,
            ResearchProviderError,
            WorkflowConfigurationError,
        ) as exc:
            self._mark_failed(job.id, str(exc))
            raise

    async def _research_sources(
        self,
        job: JobRecord,
        request: JobRunRequest,
    ) -> list[SourceDocument]:
        if not request.research_queries:
            return []

        self.jobs.transition_status(job.id, JobStatus.RESEARCHING)
        provider = _to_research_provider(job.search_provider or self.default_search_provider)
        response = await self.research_service.research(
            ResearchRequest(
                queries=request.research_queries,
                provider=provider,
                max_results=request.research_max_results,
            )
        )
        return response.sources

    def _mark_failed(self, job_id: str, error_message: str) -> None:
        try:
            self.jobs.transition_status(
                job_id,
                JobStatus.FAILED,
                error_message=error_message,
            )
        except InvalidJobStatusTransition:
            self.jobs.set_status(job_id, JobStatus.FAILED, error_message=error_message)


def _to_research_provider(provider: str) -> ResearchProviderName:
    if provider in SUPPORTED_RESEARCH_PROVIDERS:
        return provider
    raise WorkflowConfigurationError(f"Unsupported research provider: {provider}")
