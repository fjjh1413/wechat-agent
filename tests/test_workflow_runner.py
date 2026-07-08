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
)
from wechat_agent.domain import (
    ArticleDraftRequest,
    JobRunRequest,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.models import Base, JobStatus, PublicationStatus
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    JobRepository,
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


def test_workflow_runner_can_publish_after_explicit_human_review() -> None:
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

        result = asyncio.run(
            runner.run_job(
                job.id,
                JobRunRequest(
                    thumb_media_id="cover-media-id",
                    publish=True,
                    human_reviewed=True,
                ),
            )
        )
        result_status = result.job.status
        result_draft_media_id = result.draft_media_id
        result_publish_id = result.publish_id
        session.commit()

        article = ArticleRepository(session).get_article(result.article_id)
        assert article is not None
        publication = article.publications[0]
        publication_status = publication.status
        publication_draft_media_id = publication.draft_media_id
        publication_publish_id = publication.publish_id

    assert result_status == JobStatus.PUBLISHING
    assert result_draft_media_id == "draft-media-id"
    assert result_publish_id == "publish-id"
    assert publication_status == PublicationStatus.SUBMITTED
    assert publication_draft_media_id == "draft-media-id"
    assert publication_publish_id == "publish-id"
    assert fake_publisher.calls[0].title == "AI workflow: generated"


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
                    publish=True,
                    human_reviewed=True,
                ),
            )
        )
        result_status = result.job.status
        result_article_id = result.article_id
        checkpoint_records = WorkflowCheckpointRepository(session).list_checkpoints(job.id)
        checkpoints = {checkpoint.step: checkpoint.payload for checkpoint in checkpoint_records}
        session.commit()

    assert result_status == JobStatus.PUBLISHING
    assert list(checkpoints) == ["draft", "publish", "quality_check", "research", "review"]
    assert checkpoints["research"]["source_count"] == 1
    assert checkpoints["draft"]["article_id"] == result_article_id
    assert checkpoints["quality_check"]["passed"] is True
    assert checkpoints["review"]["human_reviewed"] is True
    assert checkpoints["publish"]["publish_id"] == "publish-id"
    assert len(fake_research.calls) == 1
    assert len(fake_generator.calls) == 1
    assert len(fake_quality.calls) == 1
    assert len(fake_publisher.calls) == 1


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

        with pytest.raises(MediaPipelineError, match="missing.png"):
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
        saved_job = JobRepository(session).get_job(job.id)

    assert saved_job is not None
    assert saved_job.status == JobStatus.FAILED
    assert saved_job.error_message == "Article body image does not exist: missing.png"
    assert len(fake_publisher.calls) == 1
