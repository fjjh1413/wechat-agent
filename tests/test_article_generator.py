import asyncio
import json
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from wechat_agent.agent.draft_generator import (
    ArticleDraftGenerator,
    ArticleGenerationError,
    OpenAICompatibleLLMClient,
)
from wechat_agent.domain import ArticleDraftRequest, ChatMessage, SourceDocument


class RecordingLLMClient:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        model: str,
        messages: Sequence[ChatMessage],
        response_schema: dict[str, Any],
    ) -> str:
        self.calls.append(
            {
                "model": model,
                "messages": list(messages),
                "response_schema": response_schema,
            }
        )
        return self.response


def test_generator_builds_wechat_article_from_structured_llm_output() -> None:
    llm = RecordingLLMClient(
        """
        {
          "title": "AI subscription value",
          "digest": "Evaluate each AI subscription by outcomes.",
          "content_html": "<p>The real shift is the decision standard.</p>"
        }
        """
    )
    generator = ArticleDraftGenerator(llm)
    request = ArticleDraftRequest(
        topic="AI tool subscription value",
        thumb_media_id="cover-media-id",
        author="Codex",
        target_audience="knowledge workers",
        sources=[
            SourceDocument(
                url="https://example.com/report",
                title="AI subscription report",
                content="Teams are evaluating AI tools by measurable outcomes.",
                credibility_score=0.82,
            )
        ],
    )

    article = asyncio.run(generator.generate(request, model="openai/gpt-5-mini"))

    assert article.title == "AI subscription value"
    assert article.digest == "Evaluate each AI subscription by outcomes."
    assert article.content == "<p>The real shift is the decision standard.</p>"
    assert article.thumb_media_id == "cover-media-id"
    assert article.author == "Codex"
    assert str(article.content_source_url) == "https://example.com/report"
    assert llm.calls[0]["model"] == "openai/gpt-5-mini"
    assert "AI subscription report" in llm.calls[0]["messages"][1].content


def test_generator_rejects_invalid_llm_json() -> None:
    llm = RecordingLLMClient("not json")
    generator = ArticleDraftGenerator(llm)
    request = ArticleDraftRequest(
        topic="AI tool subscription value",
        thumb_media_id="cover-media-id",
    )

    with pytest.raises(ArticleGenerationError, match="valid article JSON"):
        asyncio.run(generator.generate(request, model="openai/gpt-5-mini"))


def test_openai_compatible_client_posts_json_schema_request() -> None:
    seen_requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-5-mini"
        assert payload["response_format"]["type"] == "json_schema"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"title":"Title","digest":null,'
                                '"content_html":"<p>Body</p>"}'
                            )
                        }
                    }
                ]
            },
        )

    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = OpenAICompatibleLLMClient(
                api_base="https://llm.example/v1",
                api_key="test-key",
                http_client=http_client,
            )
            return await client.complete_json(
                model="openai/gpt-5-mini",
                messages=[ChatMessage(role="user", content="write")],
                response_schema={"type": "object"},
            )

    result = asyncio.run(run())

    assert result == '{"title":"Title","digest":null,"content_html":"<p>Body</p>"}'
    assert str(seen_requests[0].url) == "https://llm.example/v1/chat/completions"


def test_openai_compatible_client_requires_api_key() -> None:
    client = OpenAICompatibleLLMClient()

    with pytest.raises(ArticleGenerationError, match="LLM_API_KEY"):
        asyncio.run(
            client.complete_json(
                model="openai/gpt-5-mini",
                messages=[ChatMessage(role="user", content="write")],
                response_schema={"type": "object"},
            )
        )
