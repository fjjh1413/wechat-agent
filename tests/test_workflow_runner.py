import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.agent.workflow import (
    ArticleQualityReport,
    ArticleWorkflowRunner,
    JobWorkflowConflictError,
    PublicationSubmission,
    compute_article_content_hash,
)
from wechat_agent.domain import (
    ArticleDraftRequest,
    JobRunRequest,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.models import (
    ArticleStatus,
    Base,
    JobStatus,
    ModelCallStatus,
    ReviewAction,
)
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    JobRepository,
    ReviewRepository,
    WorkflowCheckpointRepository,
)
from wechat_agent.wechat.media_pipeline import MediaPipelineError


class FakeResearchService:
    def __init__(self) -> None:
        self.calls: list[ResearchRequest] = []

    async def research(self, request: ResearchRequest) -> ResearchResponse:
        self.calls.append(request)
        source = SourceDocument(
            url="https://example.com/source",
            title="Source title",
            content="Source body for drafting",
            credibility_score=0.9,
        )
        return ResearchResponse(
            provider=request.provider,
            query_count=len(request.queries),
            sources=[source],
        )


class FakeArticleGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[ArticleDraftRequest, str]] = []

    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        self.calls.append((request, model))
        return WeChatDraftArticle(
            title=f"{request.topic}: generated",
            digest="Generated digest",
            content="<p>Generated body</p>",
            thumb_media_id=request.thumb_media_id,
            author=request.author,
        )


class FakeQualityChecker:
    def __init__(self) -> None:
        self.calls: list[WeChatDraftArticle] = []

    async def check(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
    ) -> ArticleQualityReport:
        del sources
        self.calls.append(article)
        return ArticleQualityReport(passed=True, score=0.94, issues=[])


class FailingQualityChecker(FakeQualityChecker):
    async def check(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
    ) -> ArticleQualityReport:
        del sources
        self.calls.append(article)
        return ArticleQualityReport(
            passed=False,
            score=0.24,
            issues=["claim is not supported by sources"],
            blocking_issues=["claim is not supported by sources"],
            needs_revision_reason="claim is not supported by sources",
            checks=[
                {
                    "checker_name": "fact_check",
                    "score": 0.24,
                    "passed": False,
                    "severity": "blocking",
                    "message": "claim is not supported by sources",
                    "evidence": {"claim": "unsupported"},
                }
            ],
        )


class FailingArticleGenerator(FakeArticleGenerator):
    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        raise ArticleGenerationError("LLM unavailable")


class FakePublisher:
    def __init__(self) -> None:
        self.calls: list[WeChatDraftArticle] = []

    async def publish(self, article: WeChatDraftArticle) -> PublicationSubmission:
        self.calls.append(article)
        return PublicationSubmission(
            draft_media_id="draft-media-id",
            publish_id="publish-id",
        )


class FailingMediaPublisher(FakePublisher):
    async def publish(self, article: WeChatDraftArticle) -> PublicationSubmission:
        self.calls.append(article)
        raise MediaPipelineError("Article body image does not exist: missing.png")


def test_workflow_runner_researches_drafts_persists_article_and_advances_job() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_research = FakeResearchService()
    fake_generator = FakeArticleGenerator()

    with Session(engine) as session:
        job = JobRepository(session).create_job(
            topic="AI workflow",
            model="openai/gpt-5-mini",
            search_provider="exa",
        )
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=fake_generator,
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        result = asyncio.run(
            runner.run_job(
                job.id,
                JobRunRequest(
                    thumb_media_id="cover-media-id",
                    author="Codex",
                    research_queries=["AI workflow latest"],
                    research_max_results=3,
                ),
            )
        )
        session.commit()

        article = ArticleRepository(session).get_article(result.article_id)
        saved_job = JobRepository(session).get_job(job.id)
        model_calls = list(saved_job.model_calls) if saved_job is not None else []

    assert result.job.status == JobStatus.REVIEWING
    assert result.source_count == 1
    assert result.model == "openai/gpt-5-mini"
    assert fake_research.calls[0].provider == "exa"
    assert fake_research.calls[0].max_results == 3
    assert fake_generator.calls[0][0].sources[0].title == "Source title"
    assert article is not None
    assert article.title == "AI workflow: generated"
    assert len(article.sources) == 1
    assert saved_job is not None
    assert saved_job.status == JobStatus.REVIEWING
    assert len(model_calls) == 1
    assert model_calls[0].status == ModelCallStatus.SUCCEEDED
    assert model_calls[0].provider == "openai"


def test_workflow_runner_rejects_publish_with_human_review_flag_only() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_publisher = FakePublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )

        with pytest.raises(JobWorkflowConflictError, match="approved and locked"):
            asyncio.run(
                runner.run_job(
                    job.id,
                    JobRunRequest(
                        thumb_media_id="cover-media-id",
                        publish=True,
                        human_reviewed=True,
                    ),
                )
            )

    assert fake_publisher.calls == []


def test_workflow_runner_routes_failed_quality_to_needs_revision() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_quality = FailingQualityChecker()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            quality_checker=fake_quality,
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        result = asyncio.run(
            runner.run_job(
                job.id,
                JobRunRequest(thumb_media_id="cover-media-id"),
            )
        )
        article = ArticleRepository(session).get_article(result.article_id)
        checkpoints = {
            checkpoint.step: checkpoint.payload
            for checkpoint in WorkflowCheckpointRepository(session).list_checkpoints(job.id)
        }
        quality_records = []
        article_status = None
        quality_checker_name = None
        if article is not None:
            quality_records = article.quality_reports
            article_status = article.status
            quality_checker_name = (
                quality_records[0].checker_name if quality_records else None
            )
        result_status = result.job.status
        session.commit()

    assert result_status == JobStatus.NEEDS_REVISION
    assert article is not None
    assert article_status == ArticleStatus.NEEDS_REVISION
    assert checkpoints["quality_check"]["passed"] is False
    assert checkpoints["quality_check"]["needs_revision_reason"] == (
        "claim is not supported by sources"
    )
    assert len(quality_records) == 1
    assert quality_checker_name == "fact_check"


def test_langgraph_workflow_persists_each_step_with_fake_providers() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_research = FakeResearchService()
    fake_generator = FakeArticleGenerator()
    fake_quality = FakeQualityChecker()
    fake_publisher = FakePublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI graph workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=fake_generator,
            quality_checker=fake_quality,
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )

        result = asyncio.run(
            runner.run_job(
                job.id,
                JobRunRequest(
                    thumb_media_id="cover-media-id",
                    research_queries=["AI workflow latest"],
                ),
            )
        )
        result_status = result.job.status
        result_article_id = result.article_id
        checkpoint_records = WorkflowCheckpointRepository(session).list_checkpoints(job.id)
        checkpoints = {checkpoint.step: checkpoint.payload for checkpoint in checkpoint_records}
        session.commit()

    assert result_status == JobStatus.REVIEWING
    assert list(checkpoints) == ["draft", "publish", "quality_check", "research", "review"]
    assert checkpoints["research"]["source_count"] == 1
    assert checkpoints["draft"]["article_id"] == result_article_id
    assert checkpoints["quality_check"]["passed"] is True
    assert checkpoints["review"]["human_reviewed"] is False
    assert checkpoints["publish"]["skipped"] is True
    assert len(fake_research.calls) == 1
    assert len(fake_generator.calls) == 1
    assert len(fake_quality.calls) == 1
    assert len(fake_publisher.calls) == 0


def test_workflow_runner_publishes_only_approved_locked_article() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_publisher = FakePublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )
        draft_request = JobRunRequest(thumb_media_id="cover-media-id")

        draft_result = asyncio.run(runner.run_job(job.id, draft_request))
        article = ArticleRepository(session).get_article(draft_result.article_id)
        assert article is not None
        content_hash = compute_article_content_hash(article)
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.APPROVE,
            reviewer="editor@example.com",
            comment="Approved",
            content_hash=content_hash,
        )
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.LOCK,
            reviewer="editor@example.com",
            comment=None,
            content_hash=content_hash,
        )
        article.status = ArticleStatus.LOCKED
        JobRepository(session).set_status(job.id, JobStatus.APPROVED)
        session.commit()

        result = asyncio.run(
            runner.run_job(
                job.id,
                draft_request.model_copy(update={"publish": True}),
            )
        )
        result_status = result.job.status
        result_draft_media_id = result.draft_media_id
        result_publish_id = result.publish_id

    assert result_status == JobStatus.PUBLISHING
    assert result_draft_media_id == "draft-media-id"
    assert result_publish_id == "publish-id"
    assert len(fake_publisher.calls) == 1


def test_workflow_runner_publishes_current_locked_article_after_edit() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_publisher = FakePublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )
        draft_request = JobRunRequest(thumb_media_id="cover-media-id")

        draft_result = asyncio.run(runner.run_job(job.id, draft_request))
        article = ArticleRepository(session).get_article(draft_result.article_id)
        assert article is not None
        article.content = "<p>Editor changed body</p>"
        article.digest = "Editor digest"
        content_hash = compute_article_content_hash(article)
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.APPROVE,
            reviewer="editor@example.com",
            comment="Approved edited article",
            content_hash=content_hash,
        )
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.LOCK,
            reviewer="editor@example.com",
            comment=None,
            content_hash=content_hash,
        )
        article.status = ArticleStatus.LOCKED
        JobRepository(session).set_status(job.id, JobStatus.APPROVED)
        session.commit()

        asyncio.run(
            runner.run_job(
                job.id,
                draft_request.model_copy(update={"publish": True}),
            )
        )

    assert fake_publisher.calls[0].content == "<p>Editor changed body</p>"
    assert fake_publisher.calls[0].digest == "Editor digest"


def test_workflow_runner_blocks_publish_for_unlocked_article() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_publisher = FakePublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )
        draft_request = JobRunRequest(thumb_media_id="cover-media-id")
        asyncio.run(runner.run_job(job.id, draft_request))

        with pytest.raises(JobWorkflowConflictError, match="approved and locked"):
            asyncio.run(
                runner.run_job(
                    job.id,
                    draft_request.model_copy(update={"publish": True}),
                )
            )

    assert fake_publisher.calls == []


def test_langgraph_workflow_recovers_from_saved_research_checkpoint() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_research = FakeResearchService()

    with Session(engine) as session:
        job = JobRepository(session).create_job(
            topic="AI recoverable workflow",
            search_provider="exa",
        )
        failing_runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=FailingArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        with pytest.raises(ArticleGenerationError):
            asyncio.run(
                failing_runner.run_job(
                    job.id,
                    JobRunRequest(
                        thumb_media_id="cover-media-id",
                        research_queries=["AI workflow latest"],
                    ),
                )
            )
        session.commit()

        recovery_runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )
        result = asyncio.run(
            recovery_runner.run_job(
                job.id,
                JobRunRequest(
                    thumb_media_id="cover-media-id",
                    research_queries=["AI workflow latest"],
                ),
            )
        )
        checkpoint_records = WorkflowCheckpointRepository(session).list_checkpoints(job.id)

    checkpoints = {checkpoint.step: checkpoint.payload for checkpoint in checkpoint_records}
    assert result.job.status == JobStatus.REVIEWING
    assert len(fake_research.calls) == 1
    assert fake_research.calls[0].provider == "exa"
    assert checkpoints["research"]["source_count"] == 1
    assert checkpoints["draft"]["article_id"] == result.article_id


def test_langgraph_workflow_ignores_checkpoints_from_different_run_input() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_research = FakeResearchService()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI recoverable workflow")
        failing_runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=FailingArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        with pytest.raises(ArticleGenerationError):
            asyncio.run(
                failing_runner.run_job(
                    job.id,
                    JobRunRequest(
                        thumb_media_id="cover-media-id",
                        research_queries=["AI workflow latest"],
                    ),
                )
            )
        session.commit()

        recovery_runner = ArticleWorkflowRunner(
            session=session,
            research_service=fake_research,
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )
        asyncio.run(
            recovery_runner.run_job(
                job.id,
                JobRunRequest(
                    thumb_media_id="cover-media-id",
                    research_queries=["AI workflow updated"],
                ),
            )
        )

    assert len(fake_research.calls) == 2
    assert fake_research.calls[0].queries == ["AI workflow latest"]
    assert fake_research.calls[1].queries == ["AI workflow updated"]


def test_workflow_runner_rejects_jobs_that_are_not_ready_to_run() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = JobRepository(session)
        job = repository.create_job(topic="AI workflow")
        repository.set_status(job.id, JobStatus.PUBLISHED)
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        with pytest.raises(JobWorkflowConflictError, match="resumable"):
            asyncio.run(
                runner.run_job(
                    job.id,
                    JobRunRequest(thumb_media_id="cover-media-id"),
                )
            )


def test_workflow_runner_marks_job_failed_when_drafting_fails() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FailingArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        with pytest.raises(ArticleGenerationError):
            asyncio.run(
                runner.run_job(
                    job.id,
                    JobRunRequest(thumb_media_id="cover-media-id"),
                )
            )
        saved_job = JobRepository(session).get_job(job.id)

    assert saved_job is not None
    assert saved_job.status == JobStatus.FAILED
    assert saved_job.error_message == "LLM unavailable"


def test_workflow_runner_marks_job_failed_when_media_preparation_fails() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    fake_publisher = FailingMediaPublisher()

    with Session(engine) as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
            human_review_required=True,
            publisher=fake_publisher,
        )

        draft_request = JobRunRequest(thumb_media_id="cover-media-id")
        draft_result = asyncio.run(runner.run_job(job.id, draft_request))
        article = ArticleRepository(session).get_article(draft_result.article_id)
        assert article is not None
        content_hash = compute_article_content_hash(article)
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.APPROVE,
            reviewer="editor@example.com",
            comment="Approved",
            content_hash=content_hash,
        )
        ReviewRepository(session).record_action(
            article_id=article.id,
            action=ReviewAction.LOCK,
            reviewer="editor@example.com",
            comment=None,
            content_hash=content_hash,
        )
        article.status = ArticleStatus.LOCKED
        JobRepository(session).set_status(job.id, JobStatus.APPROVED)
        session.commit()

        with pytest.raises(MediaPipelineError, match="missing.png"):
            asyncio.run(
                runner.run_job(
                    job.id,
                    draft_request.model_copy(update={"publish": True}),
                )
            )
        saved_job = JobRepository(session).get_job(job.id)
        saved_status = saved_job.status if saved_job is not None else None
        saved_error = saved_job.error_message if saved_job is not None else None

    assert saved_status == JobStatus.FAILED
    assert saved_error == "Article body image does not exist: missing.png"
    assert len(fake_publisher.calls) == 1
