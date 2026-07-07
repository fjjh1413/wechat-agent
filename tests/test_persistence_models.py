from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from wechat_agent.domain import SourceDocument, WeChatDraftArticle
from wechat_agent.persistence.models import (
    ArticleStatus,
    Base,
    JobStatus,
    ModelCallStatus,
    PublicationStatus,
)
from wechat_agent.persistence.repositories import (
    ArticleRepository,
    JobRepository,
    ModelCallRepository,
    PublicationRepository,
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
