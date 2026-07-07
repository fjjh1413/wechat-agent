from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import unquote, urlparse

import nh3
from bs4 import BeautifulSoup
from bs4.element import Tag
from markdown_it import MarkdownIt

from wechat_agent.domain import WeChatDraftArticle


class ArticleContentFormat(StrEnum):
    MARKDOWN = "markdown"
    HTML = "html"


@dataclass(frozen=True)
class ArticleMediaInput:
    title: str
    content: str
    content_format: ArticleContentFormat = ArticleContentFormat.MARKDOWN
    thumb_media_id: str | None = None
    cover_image_path: Path | None = None
    image_base_dir: Path | None = None
    author: str | None = None
    digest: str | None = None
    content_source_url: str | None = None


class WeChatMediaUploader(Protocol):
    async def upload_article_image(self, access_token: str, image_path: Path) -> str: ...

    async def upload_cover_thumb(self, access_token: str, image_path: Path) -> str: ...


class MediaPipelineError(ValueError):
    pass


ALLOWED_TAGS = {
    "a",
    "b",
    "blockquote",
    "br",
    "code",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "hr",
    "i",
    "img",
    "li",
    "ol",
    "p",
    "pre",
    "section",
    "span",
    "strong",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "tr",
    "u",
    "ul",
}
ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"alt", "src", "title"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
TAG_STYLES = {
    "p": "margin:0 0 16px;line-height:1.8;font-size:16px;color:#222;",
    "h1": "margin:24px 0 16px;font-size:24px;line-height:1.35;font-weight:700;color:#111;",
    "h2": "margin:22px 0 14px;font-size:21px;line-height:1.4;font-weight:700;color:#111;",
    "h3": "margin:20px 0 12px;font-size:18px;line-height:1.45;font-weight:700;color:#111;",
    "h4": "margin:18px 0 10px;font-size:16px;line-height:1.5;font-weight:700;color:#111;",
    "blockquote": (
        "margin:16px 0;padding:10px 14px;border-left:4px solid #d9d9d9;"
        "background:#f7f7f7;color:#555;line-height:1.8;"
    ),
    "ul": "margin:0 0 16px;padding-left:22px;line-height:1.8;color:#222;",
    "ol": "margin:0 0 16px;padding-left:22px;line-height:1.8;color:#222;",
    "li": "margin:0 0 6px;line-height:1.8;",
    "a": "color:#576b95;text-decoration:none;",
    "img": "max-width:100%;height:auto;display:block;margin:16px auto;border-radius:6px;",
    "pre": (
        "margin:16px 0;padding:12px;overflow-x:auto;background:#f6f8fa;"
        "border-radius:6px;font-size:14px;line-height:1.6;"
    ),
    "code": (
        "padding:2px 4px;background:#f6f8fa;border-radius:4px;"
        "font-size:14px;font-family:Menlo,Consolas,monospace;"
    ),
    "table": "width:100%;border-collapse:collapse;margin:16px 0;font-size:14px;",
    "th": "border:1px solid #ddd;padding:8px;background:#f7f7f7;text-align:left;",
    "td": "border:1px solid #ddd;padding:8px;",
    "hr": "border:0;border-top:1px solid #e5e5e5;margin:24px 0;",
}
WECHAT_IMAGE_HOSTS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn"}


class WeChatArticleMediaPipeline:
    def __init__(self, uploader: WeChatMediaUploader) -> None:
        self.uploader = uploader
        self.markdown = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table")

    async def prepare_article(
        self,
        article_input: ArticleMediaInput,
        *,
        access_token: str,
    ) -> WeChatDraftArticle:
        content_html = self._render_content(article_input)
        soup = BeautifulSoup(_sanitize_html(content_html), "html.parser")
        await self._upload_body_images(
            soup=soup,
            article_input=article_input,
            access_token=access_token,
        )
        _apply_wechat_styles(soup)
        thumb_media_id = await self._resolve_thumb_media_id(article_input, access_token)
        return WeChatDraftArticle.model_validate(
            {
                "title": article_input.title,
                "content": _fragment_html(soup),
                "thumb_media_id": thumb_media_id,
                "author": article_input.author,
                "digest": article_input.digest,
                "content_source_url": article_input.content_source_url,
            }
        )

    def _render_content(self, article_input: ArticleMediaInput) -> str:
        if article_input.content_format == ArticleContentFormat.MARKDOWN:
            return cast(str, self.markdown.render(article_input.content))
        if article_input.content_format == ArticleContentFormat.HTML:
            return article_input.content
        raise MediaPipelineError(f"Unsupported content format: {article_input.content_format}")

    async def _upload_body_images(
        self,
        *,
        soup: BeautifulSoup,
        article_input: ArticleMediaInput,
        access_token: str,
    ) -> None:
        uploaded: dict[Path, str] = {}
        for image in soup.find_all("img"):
            if not isinstance(image, Tag):
                continue
            raw_src = image.get("src")
            if not isinstance(raw_src, str) or not raw_src.strip():
                raise MediaPipelineError("Article body image is missing src")
            src = raw_src.strip()
            if _is_wechat_image_url(src):
                continue
            if _is_external_url(src):
                raise MediaPipelineError(
                    f"Article body image must be uploaded through WeChat uploadimg: {src}"
                )
            image_path = _resolve_local_image(src, article_input.image_base_dir)
            uploaded_url = uploaded.get(image_path)
            if uploaded_url is None:
                uploaded_url = await self.uploader.upload_article_image(access_token, image_path)
                uploaded[image_path] = uploaded_url
            image["src"] = uploaded_url

    async def _resolve_thumb_media_id(
        self,
        article_input: ArticleMediaInput,
        access_token: str,
    ) -> str:
        if article_input.thumb_media_id:
            return article_input.thumb_media_id
        if article_input.cover_image_path is None:
            raise MediaPipelineError("thumb_media_id or cover_image_path is required")
        cover_path = article_input.cover_image_path.resolve()
        if not cover_path.is_file():
            raise MediaPipelineError(f"Cover image does not exist: {cover_path}")
        return await self.uploader.upload_cover_thumb(access_token, cover_path)


def _sanitize_html(html: str) -> str:
    return nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        strip_comments=True,
    )


def _apply_wechat_styles(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(True):
        if not isinstance(tag, Tag):
            continue
        style = TAG_STYLES.get(tag.name)
        if style:
            tag["style"] = style


def _fragment_html(soup: BeautifulSoup) -> str:
    return "".join(str(child) for child in soup.contents).strip()


def _resolve_local_image(src: str, image_base_dir: Path | None) -> Path:
    decoded = unquote(src)
    raw_path = Path(decoded)
    if raw_path.is_absolute():
        image_path = raw_path.resolve()
        if image_base_dir is not None:
            _ensure_within_base(image_path, image_base_dir.resolve())
    else:
        if image_base_dir is None:
            raise MediaPipelineError(f"Relative article image requires image_base_dir: {src}")
        base_dir = image_base_dir.resolve()
        image_path = (base_dir / raw_path).resolve()
        _ensure_within_base(image_path, base_dir)
    if not image_path.is_file():
        raise MediaPipelineError(f"Article body image does not exist: {image_path}")
    return image_path


def _ensure_within_base(path: Path, base_dir: Path) -> None:
    try:
        path.relative_to(base_dir)
    except ValueError as exc:
        raise MediaPipelineError(f"Article image path escapes image_base_dir: {path}") from exc


def _is_external_url(src: str) -> bool:
    parsed = urlparse(src)
    return parsed.scheme in {"http", "https"}


def _is_wechat_image_url(src: str) -> bool:
    parsed = urlparse(src)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host in WECHAT_IMAGE_HOSTS
