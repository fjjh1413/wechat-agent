import asyncio

from wechat_agent.agent.quality import CompositeArticleQualityChecker
from wechat_agent.domain import SourceDocument, WeChatDraftArticle


def test_quality_checker_blocks_claims_without_source_support() -> None:
    checker = CompositeArticleQualityChecker()
    article = WeChatDraftArticle(
        title="AI workflow",
        content="<p>2026年企业AI预算增长了300%。</p>",
        thumb_media_id="cover-media-id",
    )
    sources = [
        SourceDocument(
            url="https://example.com/source",
            title="Source",
            content="企业正在评估AI工作流，但没有披露预算增长数据。",
            credibility_score=0.8,
        )
    ]

    report = asyncio.run(checker.check(article=article, sources=sources))

    assert report.passed is False
    assert "fact_check" in {check.checker_name for check in report.checks}
    assert any("not supported" in issue for issue in report.blocking_issues)
    assert report.needs_revision_reason


def test_quality_checker_blocks_high_similarity_to_sources() -> None:
    checker = CompositeArticleQualityChecker()
    copied = (
        "企业正在把AI工具采购从尝鲜转向精细化算账，管理层更关注实际节省的时间、"
        "流程质量以及跨部门协作效率，而不是单纯比较模型参数。"
    )
    article = WeChatDraftArticle(
        title="AI workflow",
        content=f"<p>{copied}</p>",
        thumb_media_id="cover-media-id",
    )
    sources = [
        SourceDocument(
            url="https://example.com/source",
            title="Source",
            content=copied,
            credibility_score=0.8,
        )
    ]

    report = asyncio.run(checker.check(article=article, sources=sources))

    assert report.passed is False
    assert any(check.checker_name == "similarity" for check in report.checks)
    assert any("too similar" in issue for issue in report.blocking_issues)


def test_quality_checker_blocks_platform_risk_terms() -> None:
    checker = CompositeArticleQualityChecker()
    article = WeChatDraftArticle(
        title="AI workflow",
        content="<p>这个工具可以100%保证收益，稳赚不赔。</p>",
        thumb_media_id="cover-media-id",
    )

    report = asyncio.run(checker.check(article=article, sources=[]))

    assert report.passed is False
    assert any(check.checker_name == "platform_risk" for check in report.checks)
    assert any("platform risk" in issue for issue in report.blocking_issues)


def test_quality_checker_passes_supported_original_article() -> None:
    checker = CompositeArticleQualityChecker()
    article = WeChatDraftArticle(
        title="AI workflow",
        content="<p>企业正在把AI工具采购从尝鲜转向精细化算账。</p>",
        thumb_media_id="cover-media-id",
    )
    sources = [
        SourceDocument(
            url="https://example.com/source",
            title="Source",
            content="企业正在把AI工具采购从尝鲜转向精细化算账，并关注流程质量。",
            credibility_score=0.8,
        )
    ]

    report = asyncio.run(checker.check(article=article, sources=sources))

    assert report.passed is True
    assert report.score >= 0.8
    assert report.blocking_issues == []
    assert report.needs_revision_reason is None
