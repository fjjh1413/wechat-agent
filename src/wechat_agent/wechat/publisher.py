from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import SecretStr

from wechat_agent.agent.workflow import PublicationSubmission
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.client import AsyncHTTPClient, WeChatClient
from wechat_agent.wechat.media_pipeline import (
    ArticleContentFormat,
    ArticleMediaInput,
    WeChatArticleMediaPipeline,
)
from wechat_agent.wechat.token_cache import InMemoryWeChatTokenCache, WeChatTokenCache

_DEFAULT_TOKEN_CACHE = InMemoryWeChatTokenCache()


class WeChatPublisherSettings(Protocol):
    @property
    def wechat_app_id(self) -> str | None: ...

    @property
    def wechat_app_secret(self) -> SecretStr | None: ...

    @property
    def wechat_api_base_url(self) -> str: ...

    @property
    def wechat_article_content_format(self) -> str: ...

    @property
    def wechat_article_image_base_dir(self) -> str | None: ...

    @property
    def wechat_cover_image_path(self) -> str | None: ...


@dataclass(frozen=True)
class WeChatDraftSubmission:
    draft_media_id: str
    publish_id: str | None = None


class WeChatPublisher:
    def __init__(
        self,
        *,
        app_id: str,
        app_secret: str,
        base_url: str,
        content_format: ArticleContentFormat = ArticleContentFormat.HTML,
        image_base_dir: Path | None = None,
        cover_image_path: Path | None = None,
        http_client: AsyncHTTPClient | None = None,
        token_cache: WeChatTokenCache | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.base_url = base_url
        self.content_format = content_format
        self.image_base_dir = image_base_dir
        self.cover_image_path = cover_image_path
        self.http_client = http_client
        self.token_cache = token_cache

    async def submit(
        self,
        article: WeChatDraftArticle,
        *,
        publish: bool = False,
    ) -> WeChatDraftSubmission:
        async with WeChatClient(
            app_id=self.app_id,
            app_secret=self.app_secret,
            base_url=self.base_url,
            http_client=self.http_client,
            token_cache=self.token_cache,
        ) as client:
            access_token = await client.get_access_token()
            prepared_article = await self._prepare_article(
                client=client,
                article=article,
                access_token=access_token,
            )
            draft_media_id = await client.add_draft(access_token, [prepared_article])
            publish_id = None
            if publish:
                publish_id = await client.publish_draft(access_token, draft_media_id)
        return WeChatDraftSubmission(draft_media_id=draft_media_id, publish_id=publish_id)

    async def create_draft(self, article: WeChatDraftArticle) -> str:
        return (await self.submit(article, publish=False)).draft_media_id

    async def publish(self, article: WeChatDraftArticle) -> PublicationSubmission:
        submission = await self.submit(article, publish=True)
        if submission.publish_id is None:
            raise RuntimeError("publish=True did not return a publish_id")
        return PublicationSubmission(
            draft_media_id=submission.draft_media_id,
            publish_id=submission.publish_id,
        )

    async def _prepare_article(
        self,
        *,
        client: WeChatClient,
        article: WeChatDraftArticle,
        access_token: str,
    ) -> WeChatDraftArticle:
        pipeline = WeChatArticleMediaPipeline(client)
        thumb_media_id = (
            None if self.cover_image_path is not None else article.thumb_media_id
        )
        content_source_url = (
            str(article.content_source_url) if article.content_source_url is not None else None
        )
        return await pipeline.prepare_article(
            ArticleMediaInput(
                title=article.title,
                content=article.content,
                content_format=self.content_format,
                thumb_media_id=thumb_media_id,
                cover_image_path=self.cover_image_path,
                image_base_dir=self.image_base_dir,
                author=article.author,
                digest=article.digest,
                content_source_url=content_source_url,
            ),
            access_token=access_token,
        )


def build_wechat_publisher(settings: WeChatPublisherSettings) -> WeChatPublisher | None:
    app_secret = (
        settings.wechat_app_secret.get_secret_value() if settings.wechat_app_secret else None
    )
    if not settings.wechat_app_id or not app_secret:
        return None
    return WeChatPublisher(
        app_id=settings.wechat_app_id,
        app_secret=app_secret,
        base_url=settings.wechat_api_base_url,
        content_format=ArticleContentFormat(settings.wechat_article_content_format),
        image_base_dir=_optional_path(settings.wechat_article_image_base_dir),
        cover_image_path=_optional_path(settings.wechat_cover_image_path),
        token_cache=_DEFAULT_TOKEN_CACHE,
    )


def _optional_path(value: str | None) -> Path | None:
    if value is None or not value.strip():
        return None
    return Path(value)
