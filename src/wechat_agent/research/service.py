from wechat_agent.domain import ResearchRequest, ResearchResponse
from wechat_agent.research.providers import ResearchProvider
from wechat_agent.research.sources import deduplicate_sources


class ResearchConfigurationError(RuntimeError):
    pass


class ResearchService:
    def __init__(self, providers: dict[str, ResearchProvider]) -> None:
        self.providers = providers

    async def research(self, request: ResearchRequest) -> ResearchResponse:
        provider = self.providers.get(request.provider)
        if provider is None:
            raise ResearchConfigurationError(
                f"Research provider '{request.provider}' is not configured"
            )

        sources = await provider.search(request)
        deduped = deduplicate_sources(sources)[: request.max_results]
        return ResearchResponse(
            provider=request.provider,
            query_count=len(request.queries),
            sources=deduped,
        )
