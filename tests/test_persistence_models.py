from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from wechat_agent.domain import SourceDocument, WeChatDraftArticle
from wechat_agent.persistence.models import (
    ArticleStatus,
    Base,
    JobStatus,
    ModelCallStatus,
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


def test_metadata_defines_core_persistence_tables() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    table_names = set(inspect(engine).get_table_names())

    assert {
        "jobs",
        "articles",
        "sources",
        "publications",
        "model_calls",
        "workflow_checkpoints",
        "article_quality_reports",
        "article_reviews",
    }.issubset(table_names)


def test_article_repository_persists_article_with_sources() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    article = WeChatDraftArticle(
        title="AI workflow draft",
        digest="Draft digest",
        content="<p>Draft body</p>",
        thumb_media_id="cover-media-id",
        author="Codex",
    )
    source = SourceDocument(
        url="https://example.com/source",
        title="Source title",
        content="Source body",
        credibility_score=0.81,
        provider="tavily",
    )

    with Session(engine) as session:
        repository = ArticleRepository(session)
        saved = repository.create_article(article=article, sources=[source])
        session.commit()
        article_id = saved.id

    with Session(engine) as session:
        repository = ArticleRepository(session)
        loaded = repository.get_article(article_id)

    assert loaded is not None
    assert loaded.title == "AI workflow draft"
    assert loaded.status == ArticleStatus.DRAFT
    assert len(loaded.sources) == 1
    assert loaded.sources[0].url == "https://example.com/source"


def test_repositories_persist_job_publication_and_model_call() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        jobs = JobRepository(session)
        publications = PublicationRepository(session)
        model_calls = ModelCallRepository(session)

        job = jobs.create_job(
            topic="AI workflow",
            model="openai/gpt-5-mini",
            search_provider="tavily",
        )
        article = ArticleRepository(session).create_article(
            article=WeChatDraftArticle(
                title="AI workflow draft",
                content="<p>Draft body</p>",
                thumb_media_id="cover-media-id",
            ),
            sources=[],
            job_id=job.id,
        )
        publication = publications.create_publication(
            article_id=article.id,
            draft_media_id="draft-media-id",
            status=PublicationStatus.DRAFT_CREATED,
            raw_response={"media_id": "draft-media-id"},
        )
        model_call = model_calls.create_model_call(
            job_id=job.id,
            model="openai/gpt-5-mini",
            provider="openai",
            status=ModelCallStatus.SUCCEEDED,
            total_tokens=123,
        )
        jobs.set_status(job.id, JobStatus.DRAFTING)
        job_id = job.id
        publication_id = publication.id
        model_call_id = model_call.id
        session.commit()

    with Session(engine) as session:
        saved_job = JobRepository(session).get_job(job_id)

    assert saved_job is not None
    assert saved_job.status == JobStatus.DRAFTING
    assert publication_id
    assert model_call_id


def test_workflow_checkpoint_repository_upserts_step_payloads() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        checkpoints = WorkflowCheckpointRepository(session)

        first = checkpoints.save_completed(
            job_id=job.id,
            step="research",
            payload={"source_count": 1},
        )
        second = checkpoints.save_completed(
            job_id=job.id,
            step="research",
            payload={"source_count": 2},
        )
        failed = checkpoints.save_failed(
            job_id=job.id,
            step="draft",
            error_message="LLM unavailable",
            payload={"model": "openai/gpt-5-mini"},
        )
        session.commit()

        saved_research = checkpoints.get_checkpoint(job.id, "research")
        saved_steps = checkpoints.list_checkpoints(job.id)

    assert first.id == second.id
    assert saved_research is not None
    assert saved_research.status == WorkflowCheckpointStatus.COMPLETED
    assert saved_research.payload == {"source_count": 2}
    assert failed.status == WorkflowCheckpointStatus.FAILED
    assert failed.error_message == "LLM unavailable"
    assert [checkpoint.step for checkpoint in saved_steps] == ["draft", "research"]


def test_quality_report_repository_persists_checker_results() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        article = ArticleRepository(session).create_article(
            article=WeChatDraftArticle(
                title="AI workflow draft",
                content="<p>Unsupported claim</p>",
                thumb_media_id="cover-media-id",
            ),
            sources=[],
        )
        repository = QualityReportRepository(session)

        saved = repository.save_check_result(
            article_id=article.id,
            checker_name="fact_check",
            score=0.2,
            passed=False,
            severity=QualitySeverity.BLOCKING,
            message="claim is not supported by sources",
            evidence={"claim": "Unsupported claim"},
        )
        session.commit()
        article_id = article.id
        saved_id = saved.id

    with Session(engine) as session:
        loaded = QualityReportRepository(session).list_for_article(article_id)

    assert saved_id
    assert len(loaded) == 1
    assert loaded[0].checker_name == "fact_check"
    assert loaded[0].severity == QualitySeverity.BLOCKING
    assert loaded[0].evidence == {"claim": "Unsupported claim"}


def test_review_repository_records_approval_lock_and_rejection() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        article = ArticleRepository(session).create_article(
            article=WeChatDraftArticle(
                title="AI workflow draft",
                content="<p>Draft body</p>",
                thumb_media_id="cover-media-id",
            ),
            sources=[],
            job_id=job.id,
        )
        reviews = ReviewRepository(session)

        approval = reviews.record_action(
            article_id=article.id,
            action=ReviewAction.APPROVE,
            reviewer="editor@example.com",
            comment="Looks good",
            content_hash="hash-1",
        )
        lock = reviews.record_action(
            article_id=article.id,
            action=ReviewAction.LOCK,
            reviewer="editor@example.com",
            comment=None,
            content_hash="hash-1",
        )
        session.commit()
        article_id = article.id
        approval_id = approval.id
        lock_id = lock.id

    with Session(engine) as session:
        loaded = ReviewRepository(session).list_for_article(article_id)

    assert approval_id
    assert lock_id
    assert [record.action for record in loaded] == [ReviewAction.APPROVE, ReviewAction.LOCK]
    assert loaded[-1].content_hash == "hash-1"


def test_job_status_transition_rules_allow_expected_workflow() -> None:
    assert can_transition_job_status(JobStatus.CREATED, JobStatus.RESEARCHING)
    assert can_transition_job_status(JobStatus.RESEARCHING, JobStatus.DRAFTING)
    assert can_transition_job_status(JobStatus.DRAFTING, JobStatus.NEEDS_REVISION)
    assert can_transition_job_status(JobStatus.NEEDS_REVISION, JobStatus.DRAFTING)
    assert can_transition_job_status(JobStatus.DRAFTING, JobStatus.REVIEWING)
    assert can_transition_job_status(JobStatus.REVIEWING, JobStatus.APPROVED)
    assert can_transition_job_status(JobStatus.APPROVED, JobStatus.PUBLISHING)
    assert can_transition_job_status(JobStatus.PUBLISHING, JobStatus.PUBLISHED)
    assert can_transition_job_status(JobStatus.CREATED, JobStatus.FAILED)


def test_job_status_transition_rules_reject_invalid_jumps() -> None:
    assert not can_transition_job_status(JobStatus.CREATED, JobStatus.PUBLISHED)
    assert not can_transition_job_status(JobStatus.PUBLISHED, JobStatus.FAILED)


def test_job_repository_lists_jobs_with_status_filter_and_pagination() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = JobRepository(session)
        first = repository.create_job(topic="First topic")
        second = repository.create_job(topic="Second topic")
        repository.transition_status(second.id, JobStatus.RESEARCHING)
        session.commit()

        page, total = repository.list_jobs(
            status=JobStatus.CREATED,
            page=1,
            page_size=10,
        )

    assert total == 1
    assert [job.id for job in page] == [first.id]


def test_job_repository_blocks_invalid_status_transition() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = JobRepository(session)
        job = repository.create_job(topic="AI workflow")

        try:
            repository.transition_status(job.id, JobStatus.PUBLISHED)
        except InvalidJobStatusTransition as exc:
            error_message = str(exc)
        else:
            raise AssertionError("Expected invalid transition to be rejected")

    assert "created to published" in error_message


def test_job_repository_sets_completed_at_for_terminal_status() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = JobRepository(session)
        job = repository.create_job(topic="AI workflow")
        failed = repository.transition_status(
            job.id,
            JobStatus.FAILED,
            error_message="No usable sources found",
        )

    assert failed is not None
    assert failed.status == JobStatus.FAILED
    assert failed.error_message == "No usable sources found"
    assert failed.completed_at is not None
