from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from wechat_agent.agent.dependencies import get_article_generator
from wechat_agent.agent.draft_generator import ArticleDraftGenerator, ArticleGenerationError
from wechat_agent.config import Settings, get_settings
from wechat_agent.domain import (
    ArticleDraftRequest,
    ArticleDraftResponse,
    CreateDraftRequest,
    CreateDraftResponse,
    PublishStatus,
    ResearchRequest,
    ResearchResponse,
)
from wechat_agent.research.dependencies import get_research_service
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.research.service import ResearchConfigurationError, ResearchService
from wechat_agent.wechat.client import WeChatAPIError, WeChatClient

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/articles/drafts", response_model=ArticleDraftResponse)
async def generate_article_draft(
    request: ArticleDraftRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    generator: Annotated[ArticleDraftGenerator, Depends(get_article_generator)],
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ArticleDraftResponse:
    model = request.model or settings.default_model
    draft_request = request
    if not request.sources and request.research_queries:
        provider = request.research_provider or settings.default_search_provider
        if provider not in ("tavily", "firecrawl", "exa"):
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
            detail=str(exc),
        ) from exc

    return ArticleDraftResponse(
        article=article,
        model=model,
        source_count=len(draft_request.sources),
    )


@router.post("/research/sources", response_model=ResearchResponse)
async def research_sources(
    request: ResearchRequest,
    research_service: Annotated[ResearchService, Depends(get_research_service)],
) -> ResearchResponse:
    return await _run_research(research_service, request)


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
            detail=str(exc),
        ) from exc


@router.post("/wechat/drafts", response_model=CreateDraftResponse)
async def create_wechat_draft(
    request: CreateDraftRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> CreateDraftResponse:
    if settings.human_review_required and request.publish and not request.human_reviewed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="human_reviewed=true is required before publishing",
        )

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
        ) as client:
            access_token = await client.get_access_token()
            draft_media_id = await client.add_draft(access_token, [request.article])
            publish_id = None
            if request.publish:
                publish_id = await client.publish_draft(access_token, draft_media_id)
    except WeChatAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"message": str(exc), "errcode": exc.errcode, "payload": exc.payload},
        ) from exc

    return CreateDraftResponse(draft_media_id=draft_media_id, publish_id=publish_id)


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
        ) as client:
            access_token = await client.get_access_token()
            raw = await client.get_publish_status(access_token, publish_id)
    except WeChatAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"message": str(exc), "errcode": exc.errcode, "payload": exc.payload},
        ) from exc

    status_value = raw.get("publish_status")
    return PublishStatus(
        publish_id=publish_id,
        status=int(status_value) if status_value is not None else None,
        raw=raw,
    )
