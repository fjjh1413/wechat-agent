import asyncio
from typing import Any

import httpx
import pytest

from wechat_agent.domain import ResearchRequest, SourceDocument
from wechat_agent.research.providers import (
    ExaSearchProvider,
    FirecrawlSearchProvider,
    TavilySearchProvider,
)
from wechat_agent.research.sources import deduplicate_sources, normalize_url, score_source


class FakeHTTPClient:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


def test_normalize_url_removes_tracking_fragment_and_default_port() -> None:
    normalized = normalize_url("HTTPS://Example.com:443/path/?utm_source=x&b=2#section")

    assert normalized == "https://example.com/path/?b=2"


def test_deduplicate_sources_keeps_highest_credibility_document() -> None:
    weak = SourceDocument(
        url="https://example.com/report?utm_campaign=social",
        title="Weak duplicate",
        content="short",
        credibility_score=0.2,
    )
    strong = SourceDocument(
        url="https://example.com/report",
        title="Strong duplicate",
        content="longer content",
        credibility_score=0.8,
    )

    deduped = deduplicate_sources([weak, strong])

    assert len(deduped) == 1
    assert deduped[0].title == "Strong duplicate"


def test_score_source_rewards_content_and_authoritative_domains() -> None:
    score = score_source(
        url="https://www.nih.gov/news/example",
        content="x" * 1800,
        provider_score=0.65,
    )

    assert score == 0.9


def test_tavily_provider_posts_official_search_payload() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Research result",
                            "url": "https://example.com/article",
                            "content": "Search snippet",
                            "raw_content": "Full markdown body",
                            "score": 0.72,
                        }
                    ]
                },
            )
        ]
    )
    provider = TavilySearchProvider(api_key="tvly-test", http_client=fake_http)

    sources = asyncio.run(
        provider.search(
            ResearchRequest(
                queries=["AI workflow"],
                provider="tavily",
                max_results=3,
                include_domains=["example.com"],
            )
        )
    )

    assert sources[0].title == "Research result"
    assert sources[0].content == "Full markdown body"
    assert sources[0].credibility_score == 0.77
    assert fake_http.calls[0]["url"] == "https://api.tavily.com/search"
    assert fake_http.calls[0]["headers"]["Authorization"] == "Bearer tvly-test"
    assert fake_http.calls[0]["json"] == {
        "query": "AI workflow",
        "max_results": 3,
        "include_answer": False,
        "include_raw_content": "markdown",
        "search_depth": "basic",
        "include_domains": ["example.com"],
    }


def test_tavily_provider_raises_for_api_errors() -> None:
    fake_http = FakeHTTPClient([httpx.Response(401, text="unauthorized")])
    provider = TavilySearchProvider(api_key="tvly-test", http_client=fake_http)

    with pytest.raises(RuntimeError, match="Tavily"):
        asyncio.run(provider.search(ResearchRequest(queries=["AI workflow"], provider="tavily")))


def test_firecrawl_provider_posts_v2_search_payload() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "web": [
                            {
                                "title": "Firecrawl result",
                                "url": "https://example.com/firecrawl",
                                "markdown": "Clean markdown content",
                            }
                        ]
                    },
                },
            )
        ]
    )
    provider = FirecrawlSearchProvider(api_key="fc-test", http_client=fake_http)

    sources = asyncio.run(
        provider.search(
            ResearchRequest(
                queries=["AI workflow"],
                provider="firecrawl",
                max_results=2,
                exclude_domains=["spam.example"],
            )
        )
    )

    assert sources[0].provider == "firecrawl"
    assert sources[0].content == "Clean markdown content"
    assert fake_http.calls[0]["url"] == "https://api.firecrawl.dev/v2/search"
    assert fake_http.calls[0]["headers"]["Authorization"] == "Bearer fc-test"
    assert fake_http.calls[0]["json"] == {
        "query": "AI workflow",
        "limit": 2,
        "sources": ["web"],
        "scrapeOptions": {"formats": [{"type": "markdown"}]},
        "excludeDomains": ["spam.example"],
    }


def test_exa_provider_posts_search_payload_with_contents() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Exa result",
                            "url": "https://example.com/exa",
                            "text": "Full text content",
                            "highlightScores": [0.7, 0.9],
                        }
                    ]
                },
            )
        ]
    )
    provider = ExaSearchProvider(api_key="exa-test", http_client=fake_http)

    sources = asyncio.run(
        provider.search(
            ResearchRequest(
                queries=["AI workflow"],
                provider="exa",
                max_results=2,
                include_domains=["example.com"],
            )
        )
    )

    assert sources[0].provider == "exa"
    assert sources[0].content == "Full text content"
    assert sources[0].credibility_score == 0.85
    assert fake_http.calls[0]["url"] == "https://api.exa.ai/search"
    assert fake_http.calls[0]["headers"]["x-api-key"] == "exa-test"
    assert fake_http.calls[0]["json"] == {
        "query": "AI workflow",
        "numResults": 2,
        "contents": {"text": True, "highlights": True},
        "includeDomains": ["example.com"],
    }
