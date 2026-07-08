from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

ResearchProviderName = Literal["tavily", "firecrawl", "exa"]


class SourceDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: HttpUrl
    title: str
    content: str
    credibility_score: float = Field(default=0.0, ge=0.0, le=1.0)
    provider: str | None = Field(default=None, max_length=40)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class JobStatusValue(StrEnum):
    CREATED = "created"
    RESEARCHING = "researching"
    DRAFTING = "drafting"
    NEEDS_REVISION = "needs_revision"
    REVIEWING = "reviewing"
    APPROVED = "approved"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"


class ArticleStatusValue(StrEnum):
    DRAFT = "draft"
    NEEDS_REVISION = "needs_revision"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    LOCKED = "locked"
    PUBLISHED = "published"


class ArticleReviewActionValue(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    LOCK = "lock"


class JobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=160)
    model: str | None = Field(default=None, min_length=1, max_length=160)
    search_provider: ResearchProviderName | None = None


class JobAutoDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=160)
    model: str | None = Field(default=None, min_length=1, max_length=160)
    search_provider: ResearchProviderName | None = None
    thumb_media_id: str | None = Field(default=None, min_length=1)
    author: str | None = Field(default=None, max_length=64)
    target_audience: str = Field(default="WeChat Official Account readers", max_length=120)
    style_notes: str | None = Field(default=None, max_length=1000)
    research_max_results: int = Field(default=5, ge=1, le=20)


class JobStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: JobStatusValue
    error_message: str | None = Field(default=None, max_length=4000)


class ArticleReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: ArticleReviewActionValue
    reviewer: str = Field(min_length=1, max_length=160)
    comment: str | None = Field(default=None, max_length=4000)


class ArticleReviewResponse(BaseModel):
    article_id: str
    action: ArticleReviewActionValue
    article_status: ArticleStatusValue
    content_hash: str


class ArticleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=128)
    content: str | None = Field(default=None, min_length=1)
    thumb_media_id: str | None = Field(default=None, min_length=1, max_length=255)
    author: str | None = Field(default=None, max_length=64)
    digest: str | None = Field(default=None, max_length=120)
    reviewer: str = Field(min_length=1, max_length=160)
    comment: str | None = Field(default=None, max_length=4000)


class ArticleUpdateResponse(BaseModel):
    article_id: str
    article_status: ArticleStatusValue
    content_hash: str


class ArticleQualityCheckResponse(BaseModel):
    checker_name: str
    score: float = Field(ge=0.0)
    passed: bool
    severity: str
    message: str
    evidence: dict[str, Any]


class ArticleDetailResponse(BaseModel):
    article_id: str
    job_id: str | None = None
    article_status: ArticleStatusValue
    article: WeChatDraftArticle
    sources: list[SourceDocument]
    quality_reports: list[ArticleQualityCheckResponse]
    content_hash: str


class JobResponse(BaseModel):
    id: str
    topic: str
    status: JobStatusValue
    model: str | None = None
    search_provider: str | None = None
    article_id: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Pagination(BaseModel):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total_items: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class JobListResponse(BaseModel):
    data: list[JobResponse]
    pagination: Pagination


class JobRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    thumb_media_id: str = Field(min_length=1)
    author: str | None = Field(default=None, max_length=64)
    target_audience: str = Field(default="WeChat Official Account readers", max_length=120)
    style_notes: str | None = Field(default=None, max_length=1000)
    research_queries: list[str] = Field(default_factory=list, max_length=10)
    research_max_results: int = Field(default=5, ge=1, le=20)
    publish: bool = False
    human_reviewed: bool = False


class JobRunResponse(BaseModel):
    job: JobResponse
    article_id: str
    source_count: int = Field(ge=0)
    model: str
    draft_media_id: str | None = None
    publish_id: str | None = None


class JobAutoDraftResponse(BaseModel):
    job: JobResponse
    article_id: str
    article: WeChatDraftArticle
    sources: list[SourceDocument]
    source_count: int = Field(ge=0)
    model: str


class JobTaskResponse(BaseModel):
    task_id: str
    status: Literal["queued"] = "queued"
    job: JobResponse


class WeChatDraftArticle(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1)
    thumb_media_id: str = Field(min_length=1)
    author: str | None = Field(default=None, max_length=64)
    digest: str | None = Field(default=None, max_length=120)
    content_source_url: HttpUrl | None = None
    need_open_comment: int = Field(default=0, ge=0, le=1)
    only_fans_can_comment: int = Field(default=0, ge=0, le=1)
    pic_crop_235_1: str | None = None
    pic_crop_1_1: str | None = None

    @field_validator("content")
    @classmethod
    def content_must_fit_wechat_limit(cls, value: str) -> str:
        if len(value.encode("utf-8")) >= 1_000_000:
            raise ValueError("content must be smaller than 1 MB when encoded as UTF-8")
        if len(value) > 20_000:
            raise ValueError("content must be no more than 20,000 characters")
        return value

    def to_wechat_payload(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json", exclude_none=True)
        if self.content_source_url is not None:
            payload["content_source_url"] = str(self.content_source_url)
        return payload


class CreateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article: WeChatDraftArticle
    publish: bool = False
    human_reviewed: bool = False


class CreateDraftResponse(BaseModel):
    draft_media_id: str
    publish_id: str | None = None
    method: Literal["api", "browser"] = "api"
    status: str | None = None
    manual_required: bool = False
    message: str | None = None
    screenshot_path: str | None = None


class PublishStatus(BaseModel):
    publish_id: str
    status: int | None = None
    raw: dict[str, Any]


class FailureReportItem(BaseModel):
    job_id: str
    topic: str
    status: JobStatusValue
    error_message: str | None = None
    updated_at: datetime


class ModelCostSummary(BaseModel):
    call_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)


class ObservabilitySummaryResponse(BaseModel):
    jobs_by_status: dict[JobStatusValue, int]
    recent_failures: list[FailureReportItem]
    model_costs: ModelCostSummary


class ArticleDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=160)
    thumb_media_id: str = Field(min_length=1)
    model: str | None = Field(default=None, min_length=1, max_length=160)
    author: str | None = Field(default=None, max_length=64)
    target_audience: str = Field(default="公众号读者", min_length=1, max_length=120)
    style_notes: str | None = Field(default=None, max_length=1000)
    sources: list[SourceDocument] = Field(default_factory=list, max_length=20)
    research_queries: list[str] = Field(default_factory=list, max_length=10)
    research_provider: ResearchProviderName | None = None
    research_max_results: int = Field(default=5, ge=1, le=20)


class ArticleDraftResponse(BaseModel):
    article: WeChatDraftArticle
    model: str
    source_count: int = Field(ge=0)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    queries: list[str] = Field(min_length=1, max_length=10)
    provider: ResearchProviderName = "tavily"
    max_results: int = Field(default=5, ge=1, le=20)
    include_domains: list[str] = Field(default_factory=list, max_length=50)
    exclude_domains: list[str] = Field(default_factory=list, max_length=50)


class ResearchResponse(BaseModel):
    provider: ResearchProviderName
    query_count: int = Field(ge=0)
    sources: list[SourceDocument]
