from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from wechat_agent.agent.dependencies import get_article_generator, get_article_workflow_runner
from wechat_agent.agent.draft_generator import ArticleDraftGenerator, ArticleGenerationError
from wechat_agent.agent.workflow import (
    ArticleWorkflowResult,
    ArticleWorkflowRunner,
    JobWorkflowConflictError,
    JobWorkflowNotFoundError,
    WorkflowConfigurationError,
    compute_article_content_hash,
)
from wechat_agent.api.audit import record_audit_event
from wechat_agent.api.errors import sanitize_error_payload, sanitize_error_text
from wechat_agent.api.security import require_api_key
from wechat_agent.config import Settings, get_settings
from wechat_agent.domain import (
    ArticleDetailResponse,
    ArticleDraftRequest,
    ArticleDraftResponse,
    ArticleQualityCheckResponse,
    ArticleReviewActionValue,
    ArticleReviewRequest,
    ArticleReviewResponse,
    ArticleStatusValue,
    ArticleUpdateRequest,
    ArticleUpdateResponse,
    CreateDraftRequest,
    CreateDraftResponse,
    FailureReportItem,
    JobAutoDraftRequest,
    JobAutoDraftResponse,
    JobCreateRequest,
    JobListResponse,
    JobResponse,
    JobRunRequest,
    JobRunResponse,
    JobStatusUpdateRequest,
    JobStatusValue,
    JobTaskResponse,
    ModelCostSummary,
    ObservabilitySummaryResponse,
    Pagination,
    PublishStatus,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import (
    ArticleRecord,
    ArticleStatus,
    JobRecord,
    JobStatus,
    ReviewAction,
    SourceRecord,
)
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    InvalidJobStatusTransition,
    JobRepository,
    ModelCallRepository,
    ReviewRepository,
)
from wechat_agent.research.dependencies import get_research_service
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.research.service import ResearchConfigurationError, ResearchService
from wechat_agent.wechat.client import WeChatAPIError, WeChatClient
from wechat_agent.wechat.media_pipeline import MediaPipelineError
from wechat_agent.wechat.publisher import build_wechat_publisher
from wechat_agent.wechat.token_cache import InMemoryWeChatTokenCache
from wechat_agent.worker.queue import JobTaskQueue, get_job_task_queue

public_router = APIRouter()
router = APIRouter(dependencies=[Depends(require_api_key)])
_WECHAT_TOKEN_CACHE = InMemoryWeChatTokenCache()

ResearchProviderName = Literal["tavily", "firecrawl", "exa"]
SUPPORTED_RESEARCH_PROVIDERS: tuple[ResearchProviderName, ...] = ("tavily", "firecrawl", "exa")


@public_router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/jobs", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def create_job(
    http_request: Request,
    request: JobCreateRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> JobResponse:
    job = JobRepository(session).create_job(
        topic=request.topic,
        model=request.model,
        search_provider=request.search_provider,
    )
    record_audit_event(
        session=session,
        request=http_request,
        action="job.create",
        resource_type="job",
        resource_id=job.id,
        metadata_json={"topic": job.topic},
    )
    return _job_to_response(job)


@router.post(
    "/jobs/auto-drafts",
    response_model=JobAutoDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_auto_draft_job(
    http_request: Request,
    request: JobAutoDraftRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    runner: Annotated[ArticleWorkflowRunner, Depends(get_article_workflow_runner)],
) -> JobAutoDraftResponse:
    thumb_media_id = request.thumb_media_id or settings.default_thumb_media_id
    if not thumb_media_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DEFAULT_THUMB_MEDIA_ID is not configured",
        )

    job = JobRepository(session).create_job(
        topic=request.topic,
        model=request.model,
        search_provider=request.search_provider,
    )
    run_request = JobRunRequest(
        thumb_media_id=thumb_media_id,
        author=request.author,
        target_audience=request.target_audience,
        style_notes=request.style_notes,
        research_queries=[request.topic],
        research_max_results=request.research_max_results,
    )
    result = await _run_job_or_raise(
        job_id=job.id,
        request=run_request,
        session=session,
        runner=runner,
    )
    article = ArticleRepository(session).get_article(result.article_id)
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Generated article was not persisted",
        )
    record_audit_event(
        session=session,
        request=http_request,
        action="job.auto_draft",
        resource_type="job",
        resource_id=job.id,
        metadata_json={"article_id": result.article_id, "source_count": result.source_count},
    )
    return _auto_draft_result_to_response(result, article)


@router.get("/jobs", response_model=JobListResponse)
def list_jobs(
    session: Annotated[Session, Depends(get_db_session)],
    status_filter: Annotated[JobStatusValue | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> JobListResponse:
    jobs, total_items = JobRepository(session).list_jobs(
        status=_to_job_status(status_filter),
        page=page,
        page_size=page_size,
    )
    total_pages = (total_items + page_size - 1) // page_size if total_items else 0
    return JobListResponse(
        data=[_job_to_response(job) for job in jobs],
        pagination=Pagination(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
        ),
    )


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(
    job_id: str,
    session: Annotated[Session, Depends(get_db_session)],
) -> JobResponse:
    job = JobRepository(session).get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return _job_to_response(job)


@router.get("/observability/summary", response_model=ObservabilitySummaryResponse)
def get_observability_summary(
    session: Annotated[Session, Depends(get_db_session)],
) -> ObservabilitySummaryResponse:
    jobs = JobRepository(session)
    costs = ModelCallRepository(session).summarize_costs()
    return ObservabilitySummaryResponse(
        jobs_by_status={
            JobStatusValue(status.value): count for status, count in jobs.count_by_status().items()
        },
        recent_failures=[
            FailureReportItem(
                job_id=job.id,
                topic=job.topic,
                status=JobStatusValue(job.status.value),
                error_message=job.error_message,
                updated_at=job.updated_at,
            )
            for job in jobs.list_recent_failures(limit=10)
        ],
        model_costs=ModelCostSummary(
            call_count=int(costs["call_count"]),
            failed_count=int(costs["failed_count"]),
            total_tokens=int(costs["total_tokens"]),
            cost_usd=float(costs["cost_usd"]),
        ),
    )


@router.patch("/jobs/{job_id}/status", response_model=JobResponse)
def update_job_status(
    http_request: Request,
    job_id: str,
    request: JobStatusUpdateRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> JobResponse:
    try:
        job = JobRepository(session).transition_status(
            job_id,
            JobStatus(request.status.value),
            error_message=request.error_message,
        )
    except InvalidJobStatusTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    record_audit_event(
        session=session,
        request=http_request,
        action="job.status_update",
        resource_type="job",
        resource_id=job.id,
        metadata_json={"status": job.status.value},
    )
    return _job_to_response(job)


@router.post(
    "/jobs/{job_id}/tasks",
    response_model=JobTaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def enqueue_job_task(
    http_request: Request,
    job_id: str,
    request: JobRunRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    queue: Annotated[JobTaskQueue, Depends(get_job_task_queue)],
) -> JobTaskResponse:
    job = JobRepository(session).get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status != JobStatus.CREATED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} must be in created status before it can run",
        )
    if request.publish and settings.human_review_required and not request.human_reviewed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="human_reviewed=true is required before publishing",
        )

    task_id = queue.enqueue_run_job(job_id, request)
    record_audit_event(
        session=session,
        request=http_request,
        action="job.enqueue",
        resource_type="job",
        resource_id=job.id,
        metadata_json={"task_id": task_id, "publish": request.publish},
    )
    return JobTaskResponse(task_id=task_id, job=_job_to_response(job))


@router.post("/jobs/{job_id}/runs", response_model=JobRunResponse)
async def run_job(
    http_request: Request,
    job_id: str,
    request: JobRunRequest,
    session: Annotated[Session, Depends(get_db_session)],
    runner: Annotated[ArticleWorkflowRunner, Depends(get_article_workflow_runner)],
) -> JobRunResponse:
    result = await _run_job_or_raise(
        job_id=job_id,
        request=request,
        session=session,
        runner=runner,
    )
    record_audit_event(
        session=session,
        request=http_request,
        action="job.run",
        resource_type="job",
        resource_id=result.job.id,
        metadata_json={
            "article_id": result.article_id,
            "source_count": result.source_count,
            "publish": request.publish,
        },
    )
    return _workflow_result_to_response(result)


async def _run_job_or_raise(
    *,
    job_id: str,
    request: JobRunRequest,
    session: Session,
    runner: ArticleWorkflowRunner,
) -> ArticleWorkflowResult:
    try:
        return await runner.run_job(job_id, request)
    except JobWorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except JobWorkflowConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (WorkflowConfigurationError, MediaPipelineError) as exc:
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=sanitize_error_text(str(exc)),
        ) from exc
    except ResearchConfigurationError as exc:
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (ArticleGenerationError, ResearchProviderError) as exc:
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=sanitize_error_text(str(exc)),
        ) from exc


def _to_job_status(status_value: JobStatusValue | None) -> JobStatus | None:
    if status_value is None:
        return None
    return JobStatus(status_value.value)


def _job_to_response(job: JobRecord) -> JobResponse:
    return JobResponse(
        id=job.id,
        topic=job.topic,
        status=JobStatusValue(job.status.value),
        model=job.model,
        search_provider=job.search_provider,
        article_id=_latest_article_id(job),
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


def _latest_article_id(job: JobRecord) -> str | None:
    if not job.articles:
        return None
    return max(job.articles, key=lambda article: article.created_at).id


def _workflow_result_to_response(result: ArticleWorkflowResult) -> JobRunResponse:
    return JobRunResponse(
        job=_job_to_response(result.job),
        article_id=result.article_id,
        source_count=result.source_count,
        model=result.model,
        draft_media_id=result.draft_media_id,
        publish_id=result.publish_id,
    )


def _auto_draft_result_to_response(
    result: ArticleWorkflowResult,
    article: ArticleRecord,
) -> JobAutoDraftResponse:
    sources = [_source_record_to_document(source) for source in _ranked_sources(article.sources)]
    return JobAutoDraftResponse(
        job=_job_to_response(result.job),
        article_id=result.article_id,
        article=_article_record_to_draft(article),
        sources=sources,
        source_count=len(sources),
        model=result.model,
    )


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


def _source_record_to_document(source: SourceRecord) -> SourceDocument:
    return SourceDocument.model_validate(
        {
            "url": source.url,
            "title": source.title,
            "content": source.content,
            "credibility_score": source.credibility_score,
            "provider": source.provider,
        }
    )


def _ranked_sources(sources: list[SourceRecord]) -> list[SourceRecord]:
    return sorted(
        sources,
        key=lambda source: (source.credibility_score, len(source.content)),
        reverse=True,
    )


@router.get("/articles/{article_id}", response_model=ArticleDetailResponse)
def get_article(
    article_id: str,
    session: Annotated[Session, Depends(get_db_session)],
) -> ArticleDetailResponse:
    article = ArticleRepository(session).get_article(article_id)
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    return _article_detail_to_response(article)


def _article_detail_to_response(article: ArticleRecord) -> ArticleDetailResponse:
    return ArticleDetailResponse(
        article_id=article.id,
        job_id=article.job_id,
        article_status=ArticleStatusValue(article.status.value),
        article=_article_record_to_draft(article),
        sources=[_source_record_to_document(source) for source in _ranked_sources(article.sources)],
        quality_reports=[
            ArticleQualityCheckResponse(
                checker_name=report.checker_name,
                score=report.score,
                passed=report.passed,
                severity=report.severity.value,
                message=report.message,
                evidence=report.evidence,
            )
            for report in article.quality_reports
        ],
        content_hash=compute_article_content_hash(article),
    )


@router.patch("/articles/{article_id}", response_model=ArticleUpdateResponse)
def update_article(
    http_request: Request,
    article_id: str,
    request: ArticleUpdateRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> ArticleUpdateResponse:
    article = ArticleRepository(session).update_article(
        article_id,
        title=request.title,
        content=request.content,
        thumb_media_id=request.thumb_media_id,
        author=request.author,
        digest=request.digest,
        status=ArticleStatus.NEEDS_REVISION,
    )
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")

    content_hash = compute_article_content_hash(article)
    ReviewRepository(session).record_action(
        article_id=article.id,
        action=ReviewAction.EDIT,
        reviewer=request.reviewer,
        comment=request.comment,
        content_hash=content_hash,
    )
    if article.job_id:
        JobRepository(session).set_status(
            article.job_id,
            JobStatus.NEEDS_REVISION,
            error_message=request.comment or "Article was edited after review",
        )
    record_audit_event(
        session=session,
        request=http_request,
        action="article.edit",
        resource_type="article",
        resource_id=article.id,
        metadata_json={"content_hash": content_hash},
    )
    return ArticleUpdateResponse(
        article_id=article.id,
        article_status=ArticleStatusValue(article.status.value),
        content_hash=content_hash,
    )


@router.post("/articles/{article_id}/reviews", response_model=ArticleReviewResponse)
def review_article(
    http_request: Request,
    article_id: str,
    request: ArticleReviewRequest,
    session: Annotated[Session, Depends(get_db_session)],
) -> ArticleReviewResponse:
    articles = ArticleRepository(session)
    article = articles.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")

    action = ReviewAction(request.action.value)
    reviews = ReviewRepository(session)
    content_hash = compute_article_content_hash(article)
    if action == ReviewAction.APPROVE:
        articles.set_status(article.id, ArticleStatus.APPROVED)
        if article.job_id:
            JobRepository(session).set_status(article.job_id, JobStatus.APPROVED)
    elif action == ReviewAction.REJECT:
        articles.set_status(article.id, ArticleStatus.REJECTED)
        if article.job_id:
            JobRepository(session).set_status(
                article.job_id,
                JobStatus.NEEDS_REVISION,
                error_message=request.comment or "Article was rejected",
            )
    elif action == ReviewAction.LOCK:
        approval = reviews.latest_action(article_id=article.id, action=ReviewAction.APPROVE)
        if approval is None or approval.content_hash != content_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Article must have current approved content before it can be locked",
            )
        articles.set_status(article.id, ArticleStatus.LOCKED)
        if article.job_id:
            JobRepository(session).set_status(article.job_id, JobStatus.APPROVED)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported action")

    reviews.record_action(
        article_id=article.id,
        action=action,
        reviewer=request.reviewer,
        comment=request.comment,
        content_hash=content_hash,
    )
    record_audit_event(
        session=session,
        request=http_request,
        action=f"article.review.{action.value}",
        resource_type="article",
        resource_id=article.id,
        metadata_json={"content_hash": content_hash, "reviewer": request.reviewer},
    )
    return ArticleReviewResponse(
        article_id=article.id,
        action=ArticleReviewActionValue(action.value),
        article_status=ArticleStatusValue(article.status.value),
        content_hash=content_hash,
    )


@router.post("/articles/drafts", response_model=ArticleDraftResponse)
async def generate_article_draft(
    http_request: Request,
    request: ArticleDraftRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    generator: Annotated[ArticleDraftGenerator, Depends(get_article_generator)],
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ArticleDraftResponse:
    model = request.model or settings.default_model
    draft_request = request
    if not request.sources and request.research_queries:
        provider = request.research_provider or settings.default_search_provider
        if provider not in SUPPORTED_RESEARCH_PROVIDERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported research provider: {provider}",
            )
        research_response = await _run_research(
            research_service,
            ResearchRequest(
                queries=request.research_queries,
                provider=provider,
                max_results=request.research_max_results,
            ),
        )
        draft_request = request.model_copy(update={"sources": research_response.sources})

    try:
        article = await generator.generate(draft_request, model=model)
    except ArticleGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=sanitize_error_text(str(exc)),
        ) from exc

    response = ArticleDraftResponse(
        article=article,
        model=model,
        source_count=len(draft_request.sources),
    )
    record_audit_event(
        session=session,
        request=http_request,
        action="article.generate_draft",
        resource_type="article_draft",
        metadata_json={"model": model, "source_count": response.source_count},
    )
    return response


@router.post("/research/sources", response_model=ResearchResponse)
async def research_sources(
    http_request: Request,
    request: ResearchRequest,
    session: Annotated[Session, Depends(get_db_session)],
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ResearchResponse:
    response = await _run_research(research_service, request)
    record_audit_event(
        session=session,
        request=http_request,
        action="research.sources",
        resource_type="research_request",
        metadata_json={
            "provider": request.provider,
            "query_count": len(request.queries),
            "source_count": len(response.sources),
        },
    )
    return response


async def _run_research(
    research_service: ResearchService,
    request: ResearchRequest,
) -> ResearchResponse:
    try:
        return await research_service.research(request)
    except ResearchConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ResearchProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=sanitize_error_text(str(exc)),
        ) from exc


@router.post("/wechat/drafts", response_model=CreateDraftResponse)
async def create_wechat_draft(
    http_request: Request,
    request: CreateDraftRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[Session, Depends(get_db_session)],
) -> CreateDraftResponse:
    if request.publish:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Publishing requires an approved and locked workflow article",
        )

    if not settings.wechat_app_id or settings.wechat_app_secret is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WeChat credentials are not configured",
        )

    publisher = build_wechat_publisher(settings)
    if publisher is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WeChat credentials are not configured",
        )

    try:
        submission = await publisher.submit(request.article, publish=request.publish)
    except WeChatAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_wechat_error_detail(exc),
        ) from exc
    except MediaPipelineError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=sanitize_error_text(str(exc)),
        ) from exc

    record_audit_event(
        session=session,
        request=http_request,
        action="wechat.draft.create",
        resource_type="wechat_draft",
        resource_id=submission.draft_media_id,
        metadata_json={
            "method": submission.method,
            "status": submission.status,
            "manual_required": submission.manual_required,
        },
    )
    return CreateDraftResponse(
        draft_media_id=submission.draft_media_id,
        publish_id=submission.publish_id,
        method=submission.method,
        status=submission.status,
        manual_required=submission.manual_required,
        message=submission.message,
        screenshot_path=submission.screenshot_path,
    )


@router.get("/wechat/publish/{publish_id}", response_model=PublishStatus)
async def get_wechat_publish_status(
    publish_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PublishStatus:
    if not settings.wechat_app_id or settings.wechat_app_secret is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WeChat credentials are not configured",
        )

    try:
        async with WeChatClient(
            app_id=settings.wechat_app_id,
            app_secret=settings.wechat_app_secret.get_secret_value(),
            base_url=settings.wechat_api_base_url,
            token_cache=_WECHAT_TOKEN_CACHE,
        ) as client:
            access_token = await client.get_access_token()
            raw = await client.get_publish_status(access_token, publish_id)
    except WeChatAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_wechat_error_detail(exc),
        ) from exc

    status_value = raw.get("publish_status")
    return PublishStatus(
        publish_id=publish_id,
        status=int(status_value) if status_value is not None else None,
        raw=raw,
    )


def _wechat_error_detail(exc: WeChatAPIError) -> dict[str, object]:
    return {
        "message": sanitize_error_text(str(exc)),
        "errcode": exc.errcode,
        "category": exc.category.value,
        "retriable": exc.retriable,
        "status_code": exc.status_code,
        "payload": sanitize_error_payload(exc.payload),
    }
