from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from wechat_agent.domain import SourceDocument, WeChatDraftArticle
from wechat_agent.persistence.models import (
    ArticleQualityReportRecord,
    ArticleRecord,
    ArticleReviewRecord,
    ArticleStatus,
    AuditLogRecord,
    JobRecord,
    JobStatus,
    ModelCallRecord,
    ModelCallStatus,
    PublicationRecord,
    PublicationStatus,
    QualitySeverity,
    ReviewAction,
    SourceRecord,
    WorkflowCheckpointRecord,
    WorkflowCheckpointStatus,
    utc_now,
)

TERMINAL_JOB_STATUSES = frozenset({JobStatus.PUBLISHED, JobStatus.FAILED})

ALLOWED_JOB_STATUS_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.CREATED: frozenset(
        {
            JobStatus.RESEARCHING,
            JobStatus.DRAFTING,
            JobStatus.FAILED,
        }
    ),
    JobStatus.RESEARCHING: frozenset({JobStatus.DRAFTING, JobStatus.FAILED}),
    JobStatus.DRAFTING: frozenset(
        {JobStatus.NEEDS_REVISION, JobStatus.REVIEWING, JobStatus.FAILED}
    ),
    JobStatus.NEEDS_REVISION: frozenset({JobStatus.DRAFTING, JobStatus.FAILED}),
    JobStatus.REVIEWING: frozenset(
        {JobStatus.APPROVED, JobStatus.NEEDS_REVISION, JobStatus.DRAFTING, JobStatus.FAILED}
    ),
    JobStatus.APPROVED: frozenset(
        {JobStatus.NEEDS_REVISION, JobStatus.PUBLISHING, JobStatus.FAILED}
    ),
    JobStatus.PUBLISHING: frozenset({JobStatus.PUBLISHED, JobStatus.FAILED}),
    JobStatus.PUBLISHED: frozenset(),
    JobStatus.FAILED: frozenset(),
}


class InvalidJobStatusTransition(ValueError):
    def __init__(self, job_id: str, current: JobStatus, requested: JobStatus) -> None:
        super().__init__(
            f"Cannot transition job {job_id} from {current.value} to {requested.value}"
        )
        self.job_id = job_id
        self.current = current
        self.requested = requested


def can_transition_job_status(current: JobStatus, requested: JobStatus) -> bool:
    if current == requested:
        return True
    return requested in ALLOWED_JOB_STATUS_TRANSITIONS[current]


class JobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_job(
        self,
        *,
        topic: str,
        model: str | None = None,
        search_provider: str | None = None,
    ) -> JobRecord:
        record = JobRecord(
            topic=topic,
            model=model,
            search_provider=search_provider,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def get_job(self, job_id: str) -> JobRecord | None:
        return self.session.get(JobRecord, job_id)

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[JobRecord], int]:
        if page < 1:
            raise ValueError("page must be greater than or equal to 1")
        if page_size < 1:
            raise ValueError("page_size must be greater than or equal to 1")

        filters = []
        if status is not None:
            filters.append(JobRecord.status == status)

        count_statement = select(func.count()).select_from(JobRecord).where(*filters)
        total = self.session.scalar(count_statement) or 0

        statement = (
            select(JobRecord)
            .where(*filters)
            .order_by(JobRecord.created_at.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        return list(self.session.scalars(statement).all()), total

    def count_by_status(self) -> dict[JobStatus, int]:
        rows = self.session.execute(
            select(JobRecord.status, func.count(JobRecord.id)).group_by(JobRecord.status)
        )
        return {status: count for status, count in rows}

    def list_recent_failures(self, *, limit: int = 10) -> list[JobRecord]:
        statement = (
            select(JobRecord)
            .where(JobRecord.status.in_([JobStatus.FAILED, JobStatus.NEEDS_REVISION]))
            .order_by(JobRecord.updated_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(statement).all())

    def set_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error_message: str | None = None,
    ) -> JobRecord | None:
        record = self.session.get(JobRecord, job_id)
        if record is None:
            return None
        record.status = status
        record_any: Any = record
        record_any.error_message = error_message
        if status in TERMINAL_JOB_STATUSES and record.completed_at is None:
            record.completed_at = utc_now()
        if status not in TERMINAL_JOB_STATUSES:
            record_any.completed_at = None
        self.session.flush()
        return record

    def transition_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error_message: str | None = None,
    ) -> JobRecord | None:
        record = self.session.get(JobRecord, job_id)
        if record is None:
            return None
        if not can_transition_job_status(record.status, status):
            raise InvalidJobStatusTransition(job_id, record.status, status)

        record.status = status
        record_any: Any = record
        record_any.error_message = error_message
        if status in TERMINAL_JOB_STATUSES and record.completed_at is None:
            record.completed_at = utc_now()
        self.session.flush()
        return record


class ArticleRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_article(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
        job_id: str | None = None,
    ) -> ArticleRecord:
        record = ArticleRecord(
            job_id=job_id,
            title=article.title,
            content=article.content,
            thumb_media_id=article.thumb_media_id,
            author=article.author,
            digest=article.digest,
            content_source_url=str(article.content_source_url)
            if article.content_source_url is not None
            else None,
            sources=[
                SourceRecord(
                    job_id=job_id,
                    url=str(source.url),
                    title=source.title,
                    content=source.content,
                    credibility_score=source.credibility_score,
                    provider=source.provider,
                )
                for source in sources
            ],
        )
        self.session.add(record)
        self.session.flush()
        return record

    def get_article(self, article_id: str) -> ArticleRecord | None:
        statement = (
            select(ArticleRecord)
            .where(ArticleRecord.id == article_id)
            .options(
                selectinload(ArticleRecord.publications),
                selectinload(ArticleRecord.sources),
                selectinload(ArticleRecord.quality_reports),
                selectinload(ArticleRecord.reviews),
            )
        )
        return self.session.scalars(statement).first()

    def set_status(self, article_id: str, status: ArticleStatus) -> ArticleRecord | None:
        record = self.session.get(ArticleRecord, article_id)
        if record is None:
            return None
        record.status = status
        self.session.flush()
        return record

    def update_article(
        self,
        article_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        thumb_media_id: str | None = None,
        author: str | None = None,
        digest: str | None = None,
        status: ArticleStatus | None = None,
    ) -> ArticleRecord | None:
        record = self.session.get(ArticleRecord, article_id)
        if record is None:
            return None
        if title is not None:
            record.title = title
        if content is not None:
            record.content = content
        if thumb_media_id is not None:
            record.thumb_media_id = thumb_media_id
        if author is not None:
            record.author = author
        if digest is not None:
            record.digest = digest
        if status is not None:
            record.status = status
        self.session.flush()
        return record


class QualityReportRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def save_check_result(
        self,
        *,
        article_id: str,
        checker_name: str,
        score: float,
        passed: bool,
        severity: QualitySeverity,
        message: str,
        evidence: dict[str, Any] | None = None,
    ) -> ArticleQualityReportRecord:
        record = ArticleQualityReportRecord(
            article_id=article_id,
            checker_name=checker_name,
            score=score,
            passed=passed,
            severity=severity,
            message=message,
            evidence=evidence or {},
        )
        self.session.add(record)
        self.session.flush()
        return record

    def delete_for_article(self, article_id: str) -> None:
        records = self.list_for_article(article_id)
        for record in records:
            self.session.delete(record)
        self.session.flush()

    def list_for_article(self, article_id: str) -> list[ArticleQualityReportRecord]:
        statement = (
            select(ArticleQualityReportRecord)
            .where(ArticleQualityReportRecord.article_id == article_id)
            .order_by(ArticleQualityReportRecord.created_at.asc())
        )
        return list(self.session.scalars(statement).all())


class ReviewRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record_action(
        self,
        *,
        article_id: str,
        action: ReviewAction,
        reviewer: str,
        comment: str | None,
        content_hash: str,
    ) -> ArticleReviewRecord:
        record = ArticleReviewRecord(
            article_id=article_id,
            action=action,
            reviewer=reviewer,
            comment=comment,
            content_hash=content_hash,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def list_for_article(self, article_id: str) -> list[ArticleReviewRecord]:
        statement = (
            select(ArticleReviewRecord)
            .where(ArticleReviewRecord.article_id == article_id)
            .order_by(ArticleReviewRecord.created_at.asc())
        )
        return list(self.session.scalars(statement).all())

    def latest_action(
        self,
        *,
        article_id: str,
        action: ReviewAction | None = None,
    ) -> ArticleReviewRecord | None:
        filters = [ArticleReviewRecord.article_id == article_id]
        if action is not None:
            filters.append(ArticleReviewRecord.action == action)
        statement = (
            select(ArticleReviewRecord)
            .where(*filters)
            .order_by(ArticleReviewRecord.created_at.desc())
            .limit(1)
        )
        return self.session.scalars(statement).first()


class PublicationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_publication(
        self,
        *,
        article_id: str,
        status: PublicationStatus,
        draft_media_id: str | None = None,
        publish_id: str | None = None,
        raw_response: dict[str, Any] | None = None,
    ) -> PublicationRecord:
        record = PublicationRecord(
            article_id=article_id,
            draft_media_id=draft_media_id,
            publish_id=publish_id,
            status=status,
            raw_response=raw_response,
        )
        self.session.add(record)
        self.session.flush()
        return record


class ModelCallRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_model_call(
        self,
        *,
        model: str,
        status: ModelCallStatus,
        job_id: str | None = None,
        provider: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        cost_usd: float | None = None,
        request_json: dict[str, Any] | None = None,
        response_json: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> ModelCallRecord:
        record = ModelCallRecord(
            job_id=job_id,
            provider=provider,
            model=model,
            status=status,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            request_json=request_json,
            response_json=response_json,
            error_message=error_message,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def summarize_costs(self) -> dict[str, float | int]:
        call_count = self.session.scalar(select(func.count(ModelCallRecord.id))) or 0
        failed_count = (
            self.session.scalar(
                select(func.count(ModelCallRecord.id)).where(
                    ModelCallRecord.status == ModelCallStatus.FAILED
                )
            )
            or 0
        )
        total_tokens = (
            self.session.scalar(
                select(func.coalesce(func.sum(ModelCallRecord.total_tokens), 0))
            )
            or 0
        )
        cost_usd = (
            self.session.scalar(select(func.coalesce(func.sum(ModelCallRecord.cost_usd), 0)))
            or 0
        )
        return {
            "call_count": int(call_count),
            "failed_count": int(failed_count),
            "total_tokens": int(total_tokens),
            "cost_usd": float(cost_usd),
        }


class WorkflowCheckpointRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_checkpoint(self, job_id: str, step: str) -> WorkflowCheckpointRecord | None:
        statement = select(WorkflowCheckpointRecord).where(
            WorkflowCheckpointRecord.job_id == job_id,
            WorkflowCheckpointRecord.step == step,
        )
        return self.session.scalars(statement).first()

    def list_checkpoints(self, job_id: str) -> list[WorkflowCheckpointRecord]:
        statement = (
            select(WorkflowCheckpointRecord)
            .where(WorkflowCheckpointRecord.job_id == job_id)
            .order_by(WorkflowCheckpointRecord.step.asc())
        )
        return list(self.session.scalars(statement).all())

    def save_completed(
        self,
        *,
        job_id: str,
        step: str,
        payload: dict[str, Any],
    ) -> WorkflowCheckpointRecord:
        return self._upsert(
            job_id=job_id,
            step=step,
            status=WorkflowCheckpointStatus.COMPLETED,
            payload=payload,
            error_message=None,
        )

    def save_failed(
        self,
        *,
        job_id: str,
        step: str,
        error_message: str,
        payload: dict[str, Any] | None = None,
    ) -> WorkflowCheckpointRecord:
        return self._upsert(
            job_id=job_id,
            step=step,
            status=WorkflowCheckpointStatus.FAILED,
            payload=payload or {},
            error_message=error_message,
        )

    def _upsert(
        self,
        *,
        job_id: str,
        step: str,
        status: WorkflowCheckpointStatus,
        payload: dict[str, Any],
        error_message: str | None,
    ) -> WorkflowCheckpointRecord:
        record = self.get_checkpoint(job_id, step)
        if record is None:
            record = WorkflowCheckpointRecord(
                job_id=job_id,
                step=step,
                status=status,
                payload=payload,
                error_message=error_message,
            )
            self.session.add(record)
        else:
            record.status = status
            record.payload = payload
            record_any: Any = record
            record_any.error_message = error_message
        self.session.flush()
        return record


class AuditLogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record_event(
        self,
        *,
        actor: str,
        action: str,
        resource_type: str,
        outcome: str,
        resource_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        request_id: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> AuditLogRecord:
        record = AuditLogRecord(
            actor=actor,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            ip_address=ip_address,
            user_agent=user_agent,
            request_id=request_id,
            metadata_json=metadata_json or {},
        )
        self.session.add(record)
        self.session.flush()
        return record
