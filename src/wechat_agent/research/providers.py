from collections.abc import Sequence
from typing import Any, Protocol

import httpx

from wechat_agent.domain import ResearchRequest, SourceDocument
from wechat_agent.research.sources import score_source


class AsyncPostClient(Protocol):
    async def post(self, url: str, **kwargs: Any) -> httpx.Response: ...


class ResearchProvider(Protocol):
    async def search(self, request: ResearchRequest) -> list[SourceDocument]: ...


class ResearchProviderError(RuntimeError):
    pass


class BaseSearchProvider:
    provider_name: str

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float = 20.0,
        http_client: AsyncPostClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        if self._owns_client and hasattr(self._client, "aclose"):
            await self._client.aclose()

    async def __aenter__(self) -> "BaseSearchProvider":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    @staticmethod
    def _json(response: httpx.Response, provider_name: str) -> dict[str, Any]:
        if response.status_code >= 400:
            raise ResearchProviderError(
                f"{provider_name} search failed with HTTP {response.status_code}: {response.text}"
            )
        data = response.json()
        if not isinstance(data, dict):
            raise ResearchProviderError(f"{provider_name} search returned non-object JSON")
        return data


class TavilySearchProvider(BaseSearchProvider):
    provider_name = "tavily"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.tavily.com",
        timeout: float = 20.0,
        http_client: AsyncPostClient | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            http_client=http_client,
        )

    async def search(self, request: ResearchRequest) -> list[SourceDocument]:
        sources: list[SourceDocument] = []
        for query in request.queries:
            payload: dict[str, Any] = {
                "query": query,
                "max_results": request.max_results,
                "include_answer": False,
                "include_raw_content": "markdown",
                "search_depth": "basic",
            }
            if request.include_domains:
                payload["include_domains"] = request.include_domains
            if request.exclude_domains:
                payload["exclude_domains"] = request.exclude_domains

            response = await self._client.post(
                f"{self.base_url}/search",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            data = self._json(response, "Tavily")
            sources.extend(self._parse_results(data.get("results", [])))
        return sources

    def _parse_results(self, results: Any) -> list[SourceDocument]:
        return [
            _source_from_result(
                provider=self.provider_name,
                title=str(result.get("title") or result.get("url") or "Untitled"),
                url=str(result["url"]),
                content=str(result.get("raw_content") or result.get("content") or ""),
                provider_score=_number_or_none(result.get("score")),
            )
            for result in _dict_items(results)
            if result.get("url")
        ]


class FirecrawlSearchProvider(BaseSearchProvider):
    provider_name = "firecrawl"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.firecrawl.dev",
        timeout: float = 30.0,
        http_client: AsyncPostClient | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            http_client=http_client,
        )

    async def search(self, request: ResearchRequest) -> list[SourceDocument]:
        sources: list[SourceDocument] = []
        for query in request.queries:
            payload: dict[str, Any] = {
                "query": query,
                "limit": request.max_results,
                "sources": ["web"],
                "scrapeOptions": {"formats": [{"type": "markdown"}]},
            }
            if request.include_domains:
                payload["includeDomains"] = request.include_domains
            if request.exclude_domains:
                payload["excludeDomains"] = request.exclude_domains

            response = await self._client.post(
                f"{self.base_url}/v2/search",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            data = self._json(response, "Firecrawl")
            sources.extend(self._parse_results(data.get("data", {}).get("web", [])))
        return sources

    def _parse_results(self, results: Any) -> list[SourceDocument]:
        return [
            _source_from_result(
                provider=self.provider_name,
                title=str(result.get("title") or result.get("url") or "Untitled"),
                url=str(result["url"]),
                content=_first_text(
                    result.get("markdown"),
                    result.get("description"),
                    result.get("snippet"),
                ),
                provider_score=None,
            )
            for result in _dict_items(results)
            if result.get("url")
        ]


class ExaSearchProvider(BaseSearchProvider):
    provider_name = "exa"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.exa.ai",
        timeout: float = 30.0,
        http_client: AsyncPostClient | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            http_client=http_client,
        )

    async def search(self, request: ResearchRequest) -> list[SourceDocument]:
        sources: list[SourceDocument] = []
        for query in request.queries:
            payload: dict[str, Any] = {
                "query": query,
                "numResults": request.max_results,
                "contents": {"text": True, "highlights": True},
            }
            if request.include_domains:
                payload["includeDomains"] = request.include_domains
            if request.exclude_domains:
                payload["excludeDomains"] = request.exclude_domains

            response = await self._client.post(
                f"{self.base_url}/search",
                headers={"x-api-key": self.api_key, "Content-Type": "application/json"},
                json=payload,
            )
            data = self._json(response, "Exa")
            sources.extend(self._parse_results(data.get("results", [])))
        return sources

    def _parse_results(self, results: Any) -> list[SourceDocument]:
        return [
            _source_from_result(
                provider=self.provider_name,
                title=str(result.get("title") or result.get("url") or "Untitled"),
                url=str(result["url"]),
                content=_exa_content(result),
                provider_score=_highlight_score(result.get("highlightScores")),
            )
            for result in _dict_items(results)
            if result.get("url")
        ]


def _source_from_result(
    *,
    provider: str,
    title: str,
    url: str,
    content: str,
    provider_score: float | None,
) -> SourceDocument:
    return SourceDocument.model_validate(
        {
            "url": url,
            "title": title,
            "content": content,
            "credibility_score": score_source(
                url=url,
                content=content,
                provider_score=provider_score,
            ),
            "provider": provider,
        }
    )


def _dict_items(value: Any) -> Sequence[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _number_or_none(value: Any) -> float | None:
    if isinstance(value, int | float):
        return float(value)
    return None


def _highlight_score(value: Any) -> float | None:
    if isinstance(value, list) and value:
        numeric = [_number_or_none(item) for item in value]
        numeric_values = [item for item in numeric if item is not None]
        if numeric_values:
            return sum(numeric_values) / len(numeric_values)
    return None


def _exa_content(result: dict[str, Any]) -> str:
    if result.get("text"):
        return str(result["text"])
    if result.get("summary"):
        return str(result["summary"])
    highlights = result.get("highlights")
    if isinstance(highlights, list):
        return "\n".join(str(item) for item in highlights)
    return ""


def _first_text(*values: Any) -> str:
    for value in values:
        if value:
            return str(value)
    return ""
