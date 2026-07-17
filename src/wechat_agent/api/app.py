import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from wechat_agent.api.hardening import InMemoryRateLimiter, security_headers_middleware
from wechat_agent.api.observability import request_observability_middleware
from wechat_agent.api.routes import public_router, router
from wechat_agent.config import Settings, get_settings, secret_csv_values, secret_value

logger = logging.getLogger(__name__)
_NON_PRODUCTION_ENVIRONMENTS = {"local", "test"}
_SUPPORTED_RESEARCH_PROVIDERS = {"tavily", "firecrawl", "exa"}
_MIN_PRODUCTION_SECRET_LENGTH = 32


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    validate_runtime_settings(settings)
    docs_enabled = settings.environment.lower() in _NON_PRODUCTION_ENVIRONMENTS
    app = FastAPI(
        title=settings.app_name,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    if settings_override is not None:
        app.dependency_overrides[get_settings] = lambda: settings
    app.state.security_hsts_enabled = settings.security_hsts_enabled
    if settings.security_headers_enabled:
        app.middleware("http")(security_headers_middleware)
    if settings.api_rate_limit_enabled:
        rate_limiter = InMemoryRateLimiter(
            requests=settings.api_rate_limit_requests,
            window_seconds=settings.api_rate_limit_window_seconds,
        )
        app.middleware("http")(rate_limiter.middleware)
    app.middleware("http")(request_observability_middleware)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.include_router(public_router)
    app.include_router(router)
    return app


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API exception", extra={"path": request.url.path})
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


def validate_runtime_settings(settings: Settings) -> None:
    if settings.environment.lower() in _NON_PRODUCTION_ENVIRONMENTS:
        return

    issues = _production_config_issues(settings)
    if issues:
        raise RuntimeError("Invalid runtime configuration: " + "; ".join(issues))


def _production_config_issues(settings: Settings) -> list[str]:
    issues: list[str] = []
    if not settings.api_auth_enabled:
        issues.append("API auth must be enabled outside local/test environments")
    if not settings.security_headers_enabled:
        issues.append("SECURITY_HEADERS_ENABLED must be true outside local/test environments")
    if not settings.api_rate_limit_enabled:
        issues.append("API_RATE_LIMIT_ENABLED must be true outside local/test environments")

    api_keys = secret_csv_values(settings.api_auth_keys)
    if not api_keys:
        issues.append("API_AUTH_KEYS must be configured outside local/test environments")
    elif any(len(api_key) < _MIN_PRODUCTION_SECRET_LENGTH for api_key in api_keys):
        issues.append("API_AUTH_KEYS entries must be at least 32 characters in production")

    if _looks_like_local_database(settings.database_url):
        issues.append("DATABASE_URL must not use the default local development credentials")

    if not settings.wechat_app_id or not secret_value(settings.wechat_app_secret):
        issues.append("WECHAT_APP_ID and WECHAT_APP_SECRET are required for production publishing")

    provider = settings.default_search_provider
    if provider not in _SUPPORTED_RESEARCH_PROVIDERS:
        supported = sorted(_SUPPORTED_RESEARCH_PROVIDERS)
        issues.append(f"DEFAULT_SEARCH_PROVIDER must be one of {supported}")
    elif not _research_provider_key_configured(settings, provider):
        issues.append(f"{provider.upper()}_API_KEY is required for DEFAULT_SEARCH_PROVIDER")

    return issues


def _looks_like_local_database(database_url: str) -> bool:
    lowered = database_url.lower()
    return lowered.startswith("sqlite") or "wechat_agent:wechat_agent@localhost" in lowered


def _research_provider_key_configured(settings: Settings, provider: str) -> bool:
    provider_keys = {
        "tavily": settings.tavily_api_key,
        "firecrawl": settings.firecrawl_api_key,
        "exa": settings.exa_api_key,
    }
    return secret_value(provider_keys.get(provider)) is not None
