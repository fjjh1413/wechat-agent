import asyncio
from pathlib import Path

import pytest

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.media_pipeline import (
    ArticleContentFormat,
    ArticleMediaInput,
    MediaPipelineError,
    WeChatArticleMediaPipeline,
)
from wechat_agent.wechat.payloads import build_draft_payload


class FakeMediaUploader:
    def __init__(self) -> None:
        self.article_images: list[tuple[str, Path]] = []
        self.cover_images: list[tuple[str, Path]] = []

    async def upload_article_image(self, access_token: str, image_path: Path) -> str:
        self.article_images.append((access_token, image_path))
        return f"https://mmbiz.qpic.cn/uploaded/{image_path.name}"

    async def upload_cover_thumb(self, access_token: str, image_path: Path) -> str:
        self.cover_images.append((access_token, image_path))
        return "thumb-media-id"


def test_media_pipeline_prepares_markdown_article_payload(tmp_path: Path) -> None:
    body_image = tmp_path / "body.png"
    cover_image = tmp_path / "cover.jpg"
    body_image.write_bytes(b"body image")
    cover_image.write_bytes(b"cover image")
    uploader = FakeMediaUploader()
    pipeline = WeChatArticleMediaPipeline(uploader)

    article = asyncio.run(
        pipeline.prepare_article(
            ArticleMediaInput(
                title="AI workflow",
                content="# Heading\n\nBody text.\n\n![Chart](body.png)\n\n<script>x</script>",
                content_format=ArticleContentFormat.MARKDOWN,
                image_base_dir=tmp_path,
                cover_image_path=cover_image,
                author="Codex",
                digest="Digest",
            ),
            access_token="token",
        )
    )
    payload = build_draft_payload([article])

    assert isinstance(article, WeChatDraftArticle)
    assert article.thumb_media_id == "thumb-media-id"
    assert article.author == "Codex"
    assert article.digest == "Digest"
    assert "<h1" in article.content
    assert "style=" in article.content
    assert "<script" not in article.content
    assert "https://mmbiz.qpic.cn/uploaded/body.png" in article.content
    assert payload["articles"][0]["thumb_media_id"] == "thumb-media-id"
    assert payload["articles"][0]["content"] == article.content
    assert uploader.article_images == [("token", body_image.resolve())]
    assert uploader.cover_images == [("token", cover_image.resolve())]


def test_media_pipeline_sanitizes_html_and_preserves_uploaded_wechat_images() -> None:
    uploader = FakeMediaUploader()
    pipeline = WeChatArticleMediaPipeline(uploader)

    article = asyncio.run(
        pipeline.prepare_article(
            ArticleMediaInput(
                title="HTML workflow",
                content=(
                    '<section><h2>Title</h2><p onclick="bad()">Body</p>'
                    '<img src="https://mmbiz.qpic.cn/existing/body.png" alt="Existing">'
                    "<iframe src='https://evil.example'></iframe></section>"
                ),
                content_format=ArticleContentFormat.HTML,
                thumb_media_id="existing-thumb",
            ),
            access_token="token",
        )
    )

    assert article.thumb_media_id == "existing-thumb"
    assert "<iframe" not in article.content
    assert "onclick" not in article.content
    assert "https://mmbiz.qpic.cn/existing/body.png" in article.content
    assert uploader.article_images == []
    assert uploader.cover_images == []


def test_media_pipeline_rejects_external_body_images_that_were_not_uploaded() -> None:
    pipeline = WeChatArticleMediaPipeline(FakeMediaUploader())

    with pytest.raises(MediaPipelineError, match="must be uploaded"):
        asyncio.run(
            pipeline.prepare_article(
                ArticleMediaInput(
                    title="External image",
                    content='Body <img src="https://example.com/body.png">',
                    content_format=ArticleContentFormat.HTML,
                    thumb_media_id="existing-thumb",
                ),
                access_token="token",
            )
        )


def test_media_pipeline_rejects_body_images_outside_base_dir(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    outside_image = tmp_path / "outside.png"
    outside_image.write_bytes(b"outside image")
    pipeline = WeChatArticleMediaPipeline(FakeMediaUploader())

    with pytest.raises(MediaPipelineError, match="escapes image_base_dir"):
        asyncio.run(
            pipeline.prepare_article(
                ArticleMediaInput(
                    title="Escaping image",
                    content='Body <img src="../outside.png">',
                    content_format=ArticleContentFormat.HTML,
                    image_base_dir=assets_dir,
                    thumb_media_id="existing-thumb",
                ),
                access_token="token",
            )
        )
