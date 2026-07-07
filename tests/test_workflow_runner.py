import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.agent.workflow import (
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
from wechat_agent.persistence.repositories import ArticleRepository, JobRepository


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


def test_workflow_runner_rejects_jobs_that_are_not_ready_to_run() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        repository = JobRepository(session)
        job = repository.create_job(topic="AI workflow")
        repository.transition_status(job.id, JobStatus.DRAFTING)
        runner = ArticleWorkflowRunner(
            session=session,
            research_service=FakeResearchService(),
            article_generator=FakeArticleGenerator(),
            default_model="openai/gpt-5-mini",
            default_search_provider="tavily",
        )

        with pytest.raises(JobWorkflowConflictError, match="created"):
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
