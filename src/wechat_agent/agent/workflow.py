import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.agent.quality import ArticleQualityReport, CompositeArticleQualityChecker
from wechat_agent.domain import (
    ArticleDraftRequest,
    JobRunRequest,
    ResearchProviderName,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.models import (
    ArticleRecord,
    ArticleStatus,
    JobRecord,
    JobStatus,
    ModelCallStatus,
    PublicationRecord,
    PublicationStatus,
    QualitySeverity,
    ReviewAction,
    WorkflowCheckpointStatus,
)
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    InvalidJobStatusTransition,
    JobRepository,
    ModelCallRepository,
    PublicationRepository,
    QualityReportRepository,
    ReviewRepository,
    WorkflowCheckpointRepository,
    can_transition_job_status,
)
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.research.service import ResearchConfigurationError
from wechat_agent.wechat.client import WeChatAPIError
from wechat_agent.wechat.media_pipeline import MediaPipelineError


class WorkflowStep(StrEnum):
    RESEARCH = "research"
    DRAFT = "draft"
    QUALITY_CHECK = "quality_check"
    REVIEW = "review"
    PUBLISH = "publish"


class ArticleWorkflowState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1)
    sources: list[SourceDocument] = Field(default_factory=list)
    article: WeChatDraftArticle | None = None
    quality_report: ArticleQualityReport | None = None
    completed_steps: list[WorkflowStep] = Field(default_factory=list)
    human_reviewed: bool = False


def initialize_workflow(topic: str) -> ArticleWorkflowState:
    return ArticleWorkflowState(topic=topic)


class ArticleWorkflowGraphState(TypedDict, total=False):
    job_id: str
    topic: str
    request: JobRunRequest
    model: str
    author: str | None
    run_signature: str
    sources: list[SourceDocument]
    article: WeChatDraftArticle
    article_id: str
    source_count: int
    quality_report: ArticleQualityReport
    draft_media_id: str | None
    publish_id: str | None

class WorkflowResearchService(Protocol):
    async def research(self, request: ResearchRequest) -> ResearchResponse: ...


class WorkflowArticleGenerator(Protocol):
    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle: ...


class WorkflowQualityChecker(Protocol):
    async def check(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
    ) -> ArticleQualityReport: ...


@dataclass(frozen=True)
class PublicationSubmission:
    draft_media_id: str
    publish_id: str


class WorkflowPublisher(Protocol):
    async def publish(self, article: WeChatDraftArticle) -> PublicationSubmission: ...


class JobWorkflowNotFoundError(LookupError):
    pass


class JobWorkflowConflictError(ValueError):
    pass


class WorkflowConfigurationError(ValueError):
    pass


class WorkflowQualityError(ValueError):
    pass


SUPPORTED_RESEARCH_PROVIDERS: tuple[ResearchProviderName, ...] = ("tavily", "firecrawl", "exa")
RESUMABLE_JOB_STATUSES = frozenset(
    {
        JobStatus.CREATED,
        JobStatus.RESEARCHING,
        JobStatus.DRAFTING,
        JobStatus.NEEDS_REVISION,
        JobStatus.REVIEWING,
        JobStatus.APPROVED,
        JobStatus.PUBLISHING,
        JobStatus.FAILED,
    }
)
JOB_STATUS_RANK: dict[JobStatus, int] = {
    JobStatus.CREATED: 0,
    JobStatus.RESEARCHING: 1,
    JobStatus.DRAFTING: 2,
    JobStatus.NEEDS_REVISION: 2,
    JobStatus.REVIEWING: 3,
    JobStatus.APPROVED: 4,
    JobStatus.PUBLISHING: 5,
    JobStatus.PUBLISHED: 6,
    JobStatus.FAILED: -1,
}


@dataclass(frozen=True)
class ArticleWorkflowResult:
    job: JobRecord
    article_id: str
    source_count: int
    model: str
    draft_media_id: str | None = None
    publish_id: str | None = None


@dataclass(frozen=True)
class PublicationWorkflowResult:
    job: JobRecord
    publication: PublicationRecord


class ArticleWorkflowRunner:
    def __init__(
        self,
        *,
        session: Session,
        research_service: WorkflowResearchService,
        article_generator: WorkflowArticleGenerator,
        default_model: str,
        default_search_provider: str,
        quality_checker: WorkflowQualityChecker | None = None,
        default_author: str | None = None,
        human_review_required: bool = True,
        publisher: WorkflowPublisher | None = None,
    ) -> None:
        self.session = session
        self.research_service = research_service
        self.article_generator = article_generator
        self.quality_checker = quality_checker or CompositeArticleQualityChecker()
        self.default_model = default_model
        self.default_search_provider = default_search_provider
        self.default_author = default_author
        self.human_review_required = human_review_required
        self.publisher = publisher
        self.jobs = JobRepository(session)
        self.articles = ArticleRepository(session)
        self.publications = PublicationRepository(session)
        self.model_calls = ModelCallRepository(session)
        self.quality_reports = QualityReportRepository(session)
        self.reviews = ReviewRepository(session)
        self.checkpoints = WorkflowCheckpointRepository(session)
        self.graph = self._build_graph()

    async def run_job(self, job_id: str, request: JobRunRequest) -> ArticleWorkflowResult:
        job = self.jobs.get_job(job_id)
        if job is None:
            raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
        if job.status not in RESUMABLE_JOB_STATUSES:
            raise JobWorkflowConflictError(
                f"Job {job_id} must be resumable before it can run"
            )

        model = job.model or self.default_model
        author = request.author or self.default_author
        run_signature = _build_run_signature(
            topic=job.topic,
            model=model,
            author=author,
            request=request,
        )
        if job.status in {JobStatus.FAILED, JobStatus.NEEDS_REVISION}:
            self.jobs.set_status(job.id, JobStatus.CREATED, error_message=None)

        try:
            raw_state = await self.graph.ainvoke(
                {
                    "job_id": job.id,
                    "topic": job.topic,
                    "request": request,
                    "model": model,
                    "author": author,
                    "run_signature": run_signature,
                }
            )
            state = cast(ArticleWorkflowGraphState, raw_state)
            updated_job = self.jobs.get_job(job.id)
            if updated_job is None:
                raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
            return ArticleWorkflowResult(
                job=updated_job,
                article_id=state["article_id"],
                source_count=state.get("source_count", 0),
                model=model,
                draft_media_id=state.get("draft_media_id"),
                publish_id=state.get("publish_id"),
            )
        except (
            ArticleGenerationError,
            ResearchConfigurationError,
            ResearchProviderError,
            WorkflowConfigurationError,
            WorkflowQualityError,
            MediaPipelineError,
            WeChatAPIError,
        ) as exc:
            self._mark_failed(job.id, str(exc))
            raise

    def _build_graph(self) -> Any:
        graph = StateGraph(ArticleWorkflowGraphState)
        graph.add_node(WorkflowStep.RESEARCH.value, self._research_node)
        graph.add_node(WorkflowStep.DRAFT.value, self._draft_node)
        graph.add_node(WorkflowStep.QUALITY_CHECK.value, self._quality_check_node)
        graph.add_node(WorkflowStep.REVIEW.value, self._review_node)
        graph.add_node(WorkflowStep.PUBLISH.value, self._publish_node)
        graph.add_edge(START, WorkflowStep.RESEARCH.value)
        graph.add_edge(WorkflowStep.RESEARCH.value, WorkflowStep.DRAFT.value)
        graph.add_edge(WorkflowStep.DRAFT.value, WorkflowStep.QUALITY_CHECK.value)
        graph.add_conditional_edges(
            WorkflowStep.QUALITY_CHECK.value,
            _route_after_quality_check,
            {
                WorkflowStep.REVIEW.value: WorkflowStep.REVIEW.value,
                END: END,
            },
        )
        graph.add_edge(WorkflowStep.REVIEW.value, WorkflowStep.PUBLISH.value)
        graph.add_edge(WorkflowStep.PUBLISH.value, END)
        return graph.compile()

    async def _research_node(self, state: ArticleWorkflowGraphState) -> dict[str, Any]:
        step = WorkflowStep.RESEARCH
        payload = self._get_completed_payload(state["job_id"], step, state["run_signature"])
        if payload is not None:
            sources = _sources_from_payload(payload)
            return {
                "sources": sources,
                "source_count": len(sources),
            }

        try:
            sources = await self._research_sources(state["job_id"], state["request"])
            completed_payload = {
                "run_signature": state["run_signature"],
                "sources": [source.model_dump(mode="json") for source in sources],
                "source_count": len(sources),
            }
            self.checkpoints.save_completed(
                job_id=state["job_id"],
                step=step.value,
                payload=completed_payload,
            )
            self.session.commit()
            return {"sources": sources, "source_count": len(sources)}
        except Exception as exc:
            self._save_failed_checkpoint(state["job_id"], step, exc)
            raise

    async def _draft_node(self, state: ArticleWorkflowGraphState) -> dict[str, Any]:
        step = WorkflowStep.DRAFT
        payload = self._get_completed_payload(state["job_id"], step, state["run_signature"])
        if payload is not None:
            return _draft_state_from_payload(payload)

        try:
            self._ensure_job_status(state["job_id"], JobStatus.DRAFTING)
            request = state["request"]
            draft_request = ArticleDraftRequest(
                topic=state["topic"],
                thumb_media_id=request.thumb_media_id,
                model=state["model"],
                author=state.get("author"),
                target_audience=request.target_audience,
                style_notes=request.style_notes,
                sources=state.get("sources", []),
            )
            article = await self.article_generator.generate(draft_request, model=state["model"])
            self.model_calls.create_model_call(
                job_id=state["job_id"],
                provider=_model_provider(state["model"]),
                model=state["model"],
                status=ModelCallStatus.SUCCEEDED,
                request_json={
                    "topic": draft_request.topic,
                    "source_count": len(draft_request.sources),
                },
                response_json={"title": article.title},
            )
            article_record = self.articles.create_article(
                article=article,
                sources=state.get("sources", []),
                job_id=state["job_id"],
            )
            completed_payload = {
                "run_signature": state["run_signature"],
                "article_id": article_record.id,
                "article": article.model_dump(mode="json"),
            }
            self.checkpoints.save_completed(
                job_id=state["job_id"],
                step=step.value,
                payload=completed_payload,
            )
            self.session.commit()
            return {
                "article": article,
                "article_id": article_record.id,
            }
        except Exception as exc:
            self.model_calls.create_model_call(
                job_id=state["job_id"],
                provider=_model_provider(state["model"]),
                model=state["model"],
                status=ModelCallStatus.FAILED,
                request_json={"topic": state["topic"]},
                error_message=str(exc),
            )
            self._save_failed_checkpoint(state["job_id"], step, exc)
            raise

    async def _quality_check_node(self, state: ArticleWorkflowGraphState) -> dict[str, Any]:
        step = WorkflowStep.QUALITY_CHECK
        payload = self._get_completed_payload(state["job_id"], step, state["run_signature"])
        if payload is not None:
            report = ArticleQualityReport.model_validate(_without_metadata(payload))
            return {"quality_report": report}

        try:
            report = await self.quality_checker.check(
                article=state["article"],
                sources=state.get("sources", []),
            )
            self._save_quality_report(
                article_id=state["article_id"],
                report=report,
            )
            payload = {
                "run_signature": state["run_signature"],
                **report.model_dump(mode="json"),
            }
            self.checkpoints.save_completed(
                job_id=state["job_id"],
                step=step.value,
                payload=payload,
            )
            if not report.passed:
                self.articles.set_status(state["article_id"], ArticleStatus.NEEDS_REVISION)
                self.jobs.set_status(
                    state["job_id"],
                    JobStatus.NEEDS_REVISION,
                    error_message=report.needs_revision_reason or "quality check failed",
                )
                self.session.commit()
                return {"quality_report": report}
            self.session.commit()
            return {"quality_report": report}
        except Exception as exc:
            self._save_failed_checkpoint(state["job_id"], step, exc)
            raise

    async def _review_node(self, state: ArticleWorkflowGraphState) -> dict[str, Any]:
        step = WorkflowStep.REVIEW
        payload = self._get_completed_payload(state["job_id"], step, state["run_signature"])
        if payload is not None:
            return {}

        try:
            self._ensure_job_status(state["job_id"], JobStatus.REVIEWING)
            self.articles.set_status(state["article_id"], ArticleStatus.IN_REVIEW)
            request = state["request"]
            completed_payload = {
                "run_signature": state["run_signature"],
                "human_reviewed": request.human_reviewed,
                "publish": request.publish,
            }
            self.checkpoints.save_completed(
                job_id=state["job_id"],
                step=step.value,
                payload=completed_payload,
            )
            self.session.commit()
            return {}
        except Exception as exc:
            self._save_failed_checkpoint(state["job_id"], step, exc)
            raise

    async def _publish_node(self, state: ArticleWorkflowGraphState) -> dict[str, Any]:
        step = WorkflowStep.PUBLISH
        payload = self._get_completed_payload(state["job_id"], step, state["run_signature"])
        if payload is not None and not (payload.get("skipped") and state["request"].publish):
            return {
                "draft_media_id": payload.get("draft_media_id"),
                "publish_id": payload.get("publish_id"),
            }

        try:
            if not state["request"].publish:
                self.checkpoints.save_completed(
                    job_id=state["job_id"],
                    step=step.value,
                    payload={
                        "run_signature": state["run_signature"],
                        "skipped": True,
                        "draft_media_id": None,
                        "publish_id": None,
                    },
                )
                self.session.commit()
                return {"draft_media_id": None, "publish_id": None}
            article_record = self.articles.get_article(state["article_id"])
            if article_record is None:
                raise JobWorkflowNotFoundError(f"Article not found: {state['article_id']}")
            publish_result = await self._publish_article(
                job_id=state["job_id"],
                article=_article_record_to_draft(article_record),
                article_id=state["article_id"],
            )
            publication = publish_result.publication
            completed_payload = {
                "run_signature": state["run_signature"],
                "publication_id": publication.id,
                "draft_media_id": publication.draft_media_id,
                "publish_id": publication.publish_id,
            }
            self.checkpoints.save_completed(
                job_id=state["job_id"],
                step=step.value,
                payload=completed_payload,
            )
            self.session.commit()
            return {
                "draft_media_id": publication.draft_media_id,
                "publish_id": publication.publish_id,
            }
        except Exception as exc:
            self._save_failed_checkpoint(state["job_id"], step, exc)
            raise

    async def _research_sources(
        self,
        job_id: str,
        request: JobRunRequest,
    ) -> list[SourceDocument]:
        if not request.research_queries:
            return []

        self._ensure_job_status(job_id, JobStatus.RESEARCHING)
        job = self.jobs.get_job(job_id)
        if job is None:
            raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
        provider = _to_research_provider(job.search_provider or self.default_search_provider)
        response = await self.research_service.research(
            ResearchRequest(
                queries=request.research_queries,
                provider=provider,
                max_results=request.research_max_results,
            )
        )
        return response.sources

    def _get_completed_payload(
        self,
        job_id: str,
        step: WorkflowStep,
        run_signature: str,
    ) -> dict[str, Any] | None:
        checkpoint = self.checkpoints.get_checkpoint(job_id, step.value)
        if checkpoint is None or checkpoint.status != WorkflowCheckpointStatus.COMPLETED:
            return None
        if checkpoint.payload.get("run_signature") != run_signature:
            return None
        return checkpoint.payload

    def _save_failed_checkpoint(
        self,
        job_id: str,
        step: WorkflowStep,
        exc: Exception,
    ) -> None:
        self.checkpoints.save_failed(
            job_id=job_id,
            step=step.value,
            error_message=str(exc),
        )

    def _mark_failed(self, job_id: str, error_message: str) -> None:
        try:
            self.jobs.transition_status(
                job_id,
                JobStatus.FAILED,
                error_message=error_message,
            )
        except InvalidJobStatusTransition:
            self.jobs.set_status(job_id, JobStatus.FAILED, error_message=error_message)

    def _ensure_job_status(self, job_id: str, status: JobStatus) -> JobRecord:
        job = self.jobs.get_job(job_id)
        if job is None:
            raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
        if job.status == status or JOB_STATUS_RANK[job.status] >= JOB_STATUS_RANK[status]:
            return job
        if can_transition_job_status(job.status, status):
            updated = self.jobs.transition_status(job_id, status)
            if updated is None:
                raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
            return updated
        if job.status == JobStatus.FAILED:
            updated = self.jobs.set_status(job_id, status, error_message=None)
            if updated is None:
                raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
            return updated
        raise InvalidJobStatusTransition(job_id, job.status, status)

    async def _publish_article(
        self,
        *,
        job_id: str,
        article: WeChatDraftArticle,
        article_id: str,
    ) -> PublicationWorkflowResult:
        if self.publisher is None:
            raise WorkflowConfigurationError("WeChat publisher is not configured")

        approved_job = self.jobs.get_job(job_id)
        if approved_job is None:
            raise JobWorkflowNotFoundError(f"Job not found: {job_id}")
        article_record = self.articles.get_article(article_id)
        if not _is_article_approved_and_locked(article_record, self.reviews):
            raise JobWorkflowConflictError("Article must be approved and locked before publishing")
        if approved_job.status != JobStatus.APPROVED:
            raise JobWorkflowConflictError("Job must be approved before publishing")
        publishing_job = self._ensure_job_status(approved_job.id, JobStatus.PUBLISHING)

        submission = await self.publisher.publish(article)
        publication = self.publications.create_publication(
            article_id=article_id,
            status=PublicationStatus.SUBMITTED,
            draft_media_id=submission.draft_media_id,
            publish_id=submission.publish_id,
            raw_response={"publish_id": submission.publish_id},
        )
        return PublicationWorkflowResult(job=publishing_job, publication=publication)

    def _save_quality_report(self, *, article_id: str, report: ArticleQualityReport) -> None:
        self.quality_reports.delete_for_article(article_id)
        for check in report.checks:
            self.quality_reports.save_check_result(
                article_id=article_id,
                checker_name=check.checker_name,
                score=check.score,
                passed=check.passed,
                severity=QualitySeverity(check.severity),
                message=check.message,
                evidence=dict(check.evidence),
            )


def _sources_from_payload(payload: dict[str, Any]) -> list[SourceDocument]:
    raw_sources = payload.get("sources", [])
    if not isinstance(raw_sources, list):
        return []
    return [SourceDocument.model_validate(raw_source) for raw_source in raw_sources]


def _draft_state_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw_article = payload.get("article")
    if not isinstance(raw_article, dict):
        raise WorkflowConfigurationError("Draft checkpoint is missing article payload")
    article_id = payload.get("article_id")
    if not isinstance(article_id, str):
        raise WorkflowConfigurationError("Draft checkpoint is missing article_id")
    return {
        "article": WeChatDraftArticle.model_validate(raw_article),
        "article_id": article_id,
    }


def _without_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key != "run_signature"}


def _route_after_quality_check(state: ArticleWorkflowGraphState) -> str:
    report = state.get("quality_report")
    if report is not None and not report.passed:
        return END
    return WorkflowStep.REVIEW.value


def compute_article_content_hash(article: ArticleRecord) -> str:
    payload = {
        "title": article.title,
        "content": article.content,
        "thumb_media_id": article.thumb_media_id,
        "author": article.author,
        "digest": article.digest,
        "content_source_url": article.content_source_url,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _article_record_to_draft(article: ArticleRecord) -> WeChatDraftArticle:
    return WeChatDraftArticle.model_validate(
        {
            "title": article.title,
            "content": article.content,
            "thumb_media_id": article.thumb_media_id,
            "author": article.author,
            "digest": article.digest,
            "content_source_url": article.content_source_url,
        }
    )


def _is_article_approved_and_locked(
    article: ArticleRecord | None,
    reviews: ReviewRepository,
) -> bool:
    if article is None or article.status != ArticleStatus.LOCKED:
        return False
    content_hash = compute_article_content_hash(article)
    approval = reviews.latest_action(article_id=article.id, action=ReviewAction.APPROVE)
    lock = reviews.latest_action(article_id=article.id, action=ReviewAction.LOCK)
    if approval is None or lock is None:
        return False
    return approval.content_hash == content_hash and lock.content_hash == content_hash


def _to_research_provider(provider: str) -> ResearchProviderName:
    if provider in SUPPORTED_RESEARCH_PROVIDERS:
        return provider
    raise WorkflowConfigurationError(f"Unsupported research provider: {provider}")


def _model_provider(model: str) -> str | None:
    if "/" not in model:
        return None
    return model.split("/", 1)[0]


def _build_run_signature(
    *,
    topic: str,
    model: str,
    author: str | None,
    request: JobRunRequest,
) -> str:
    payload = {
        "topic": topic,
        "model": model,
        "author": author,
        "request": request.model_dump(
            mode="json",
            exclude={"publish", "human_reviewed"},
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
