from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class JobStatus(StrEnum):
    CREATED = "created"
    RESEARCHING = "researching"
    DRAFTING = "drafting"
    NEEDS_REVISION = "needs_revision"
    REVIEWING = "reviewing"
    APPROVED = "approved"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"


class ArticleStatus(StrEnum):
    DRAFT = "draft"
    NEEDS_REVISION = "needs_revision"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    LOCKED = "locked"
    PUBLISHED = "published"


class PublicationStatus(StrEnum):
    DRAFT_CREATED = "draft_created"
    SUBMITTED = "submitted"
    PUBLISHED = "published"
    FAILED = "failed"


class ModelCallStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class WorkflowCheckpointStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class QualitySeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


class ReviewAction(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    EDIT = "edit"
    LOCK = "lock"


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


class JobRecord(TimestampMixin, Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    topic: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, native_enum=False),
        default=JobStatus.CREATED,
        nullable=False,
        index=True,
    )
    model: Mapped[str] = mapped_column(String(160), nullable=True)
    search_provider: Mapped[str] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    articles: Mapped[list["ArticleRecord"]] = relationship(back_populates="job")
    sources: Mapped[list["SourceRecord"]] = relationship(back_populates="job")
    model_calls: Mapped[list["ModelCallRecord"]] = relationship(back_populates="job")
    workflow_checkpoints: Mapped[list["WorkflowCheckpointRecord"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )


class ArticleRecord(TimestampMixin, Base):
    __tablename__ = "articles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    thumb_media_id: Mapped[str] = mapped_column(String(255), nullable=False)
    author: Mapped[str] = mapped_column(String(64), nullable=True)
    digest: Mapped[str] = mapped_column(String(120), nullable=True)
    content_source_url: Mapped[str] = mapped_column(String(2048), nullable=True)
    status: Mapped[ArticleStatus] = mapped_column(
        Enum(ArticleStatus, native_enum=False),
        default=ArticleStatus.DRAFT,
        nullable=False,
        index=True,
    )

    job: Mapped["JobRecord"] = relationship(back_populates="articles")
    sources: Mapped[list["SourceRecord"]] = relationship(
        back_populates="article",
        cascade="all, delete-orphan",
    )
    publications: Mapped[list["PublicationRecord"]] = relationship(back_populates="article")
    quality_reports: Mapped[list["ArticleQualityReportRecord"]] = relationship(
        back_populates="article",
        cascade="all, delete-orphan",
    )
    reviews: Mapped[list["ArticleReviewRecord"]] = relationship(
        back_populates="article",
        cascade="all, delete-orphan",
    )


class SourceRecord(TimestampMixin, Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    article_id: Mapped[str] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=True,
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    credibility_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    provider: Mapped[str] = mapped_column(String(40), nullable=True)

    job: Mapped["JobRecord"] = relationship(back_populates="sources")
    article: Mapped["ArticleRecord"] = relationship(back_populates="sources")


class PublicationRecord(TimestampMixin, Base):
    __tablename__ = "publications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    article_id: Mapped[str] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"))
    draft_media_id: Mapped[str] = mapped_column(String(255), nullable=True)
    publish_id: Mapped[str] = mapped_column(String(255), index=True, nullable=True)
    status: Mapped[PublicationStatus] = mapped_column(
        Enum(PublicationStatus, native_enum=False),
        default=PublicationStatus.DRAFT_CREATED,
        nullable=False,
        index=True,
    )
    raw_response: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=True)

    article: Mapped["ArticleRecord"] = relationship(back_populates="publications")


class ArticleQualityReportRecord(TimestampMixin, Base):
    __tablename__ = "article_quality_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    article_id: Mapped[str] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    checker_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    passed: Mapped[bool] = mapped_column(nullable=False)
    severity: Mapped[QualitySeverity] = mapped_column(
        Enum(QualitySeverity, native_enum=False),
        nullable=False,
        index=True,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    article: Mapped["ArticleRecord"] = relationship(back_populates="quality_reports")


class ArticleReviewRecord(TimestampMixin, Base):
    __tablename__ = "article_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    article_id: Mapped[str] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action: Mapped[ReviewAction] = mapped_column(
        Enum(ReviewAction, native_enum=False),
        nullable=False,
        index=True,
    )
    reviewer: Mapped[str] = mapped_column(String(160), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    article: Mapped["ArticleRecord"] = relationship(back_populates="reviews")


class ModelCallRecord(TimestampMixin, Base):
    __tablename__ = "model_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    provider: Mapped[str] = mapped_column(String(80), nullable=True)
    model: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[ModelCallStatus] = mapped_column(
        Enum(ModelCallStatus, native_enum=False),
        default=ModelCallStatus.SUCCEEDED,
        nullable=False,
        index=True,
    )
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), nullable=True)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=True)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)

    job: Mapped["JobRecord"] = relationship(back_populates="model_calls")


class WorkflowCheckpointRecord(TimestampMixin, Base):
    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        UniqueConstraint("job_id", "step", name="uq_workflow_checkpoints_job_step"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[WorkflowCheckpointStatus] = mapped_column(
        Enum(WorkflowCheckpointStatus, native_enum=False),
        nullable=False,
        index=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)

    job: Mapped["JobRecord"] = relationship(back_populates="workflow_checkpoints")


class AuditLogRecord(TimestampMixin, Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(255), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str] = mapped_column(String(512), nullable=True)
    request_id: Mapped[str] = mapped_column(String(80), nullable=True, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False)
