from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wechat_agent.domain import ArticleDraftRequest, ChatMessage, WeChatDraftArticle


class LLMClient(Protocol):
    async def complete_json(
        self,
        *,
        model: str,
        messages: Sequence[ChatMessage],
        response_schema: dict[str, Any],
    ) -> str:
        ...


class ArticleGenerationError(RuntimeError):
    pass


class ArticleDraftLLMOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=128)
    digest: str | None = Field(default=None, max_length=120)
    content_html: str = Field(min_length=1)


class LiteLLMClient:
    def __init__(self, *, api_base: str | None = None, api_key: str | None = None) -> None:
        self.api_base = api_base
        self.api_key = api_key

    async def complete_json(
        self,
        *,
        model: str,
        messages: Sequence[ChatMessage],
        response_schema: dict[str, Any],
    ) -> str:
        try:
            from litellm import acompletion
        except ModuleNotFoundError as exc:
            raise ArticleGenerationError(
                "litellm is not installed; run python -m pip install -e \".[dev]\""
            ) from exc

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [message.model_dump() for message in messages],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "wechat_article_draft",
                    "schema": response_schema,
                    "strict": True,
                },
            },
        }
        if self.api_base:
            kwargs["api_base"] = self.api_base
        if self.api_key:
            kwargs["api_key"] = self.api_key

        response = await acompletion(**kwargs)
        content = response.choices[0].message.content
        if not content:
            raise ArticleGenerationError("LLM response did not include content")
        return str(content)


class ArticleDraftGenerator:
    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        messages = build_article_messages(request)
        raw_output = await self.llm_client.complete_json(
            model=model,
            messages=messages,
            response_schema=ArticleDraftLLMOutput.model_json_schema(),
        )

        try:
            structured = ArticleDraftLLMOutput.model_validate_json(raw_output)
        except ValidationError as exc:
            raise ArticleGenerationError("LLM did not return valid article JSON") from exc

        first_source_url = request.sources[0].url if request.sources else None
        return WeChatDraftArticle(
            title=structured.title,
            digest=structured.digest,
            content=structured.content_html,
            thumb_media_id=request.thumb_media_id,
            author=request.author,
            content_source_url=first_source_url,
        )


def build_article_messages(request: ArticleDraftRequest) -> list[ChatMessage]:
    style_notes = request.style_notes or (
        "High information density, clear judgment, natural prose, no vague slogans."
    )
    return [
        ChatMessage(
            role="system",
            content=(
                "You are a rigorous WeChat Official Account writer. "
                "Write the article in Simplified Chinese. "
                "Return only an object matching the JSON schema. "
                "Do not output Markdown code fences. "
                "Do not invent facts unsupported by the provided sources."
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"Topic: {request.topic}\n"
                f"Target audience: {request.target_audience}\n"
                f"Style notes: {style_notes}\n"
                "Required fields: title, digest, content_html.\n"
                "content_html must be an HTML fragment suitable for a WeChat article body. "
                "Use clear paragraphs and avoid external image links.\n\n"
                f"Reference sources:\n{_format_sources(request)}"
            ),
        ),
    ]


def _format_sources(request: ArticleDraftRequest) -> str:
    if not request.sources:
        return (
            "No external sources. Write an analytical framework based only on the topic, "
            "and avoid concrete factual claims."
        )

    formatted_sources: list[str] = []
    for index, source in enumerate(request.sources, start=1):
        excerpt = source.content[:1200]
        formatted_sources.append(
            "\n".join(
                [
                    f"[{index}] {source.title}",
                    f"URL: {source.url}",
                    f"Credibility: {source.credibility_score:.2f}",
                    f"Excerpt: {excerpt}",
                ]
            )
        )
    return "\n\n".join(formatted_sources)
