from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from wechat_agent.config import Settings, get_settings

API_KEY_HEADER_NAME = "X-API-Key"
_api_key_header = APIKeyHeader(name=API_KEY_HEADER_NAME, auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    actor: str
    api_key_id: str | None = None


async def require_api_key(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    api_key: Annotated[str | None, Security(_api_key_header)],
) -> AuthenticatedPrincipal:
    if not settings.api_auth_enabled:
        principal = AuthenticatedPrincipal(actor="anonymous")
        request.state.principal = principal
        return principal

    configured_keys = _configured_api_keys(settings)
    if not configured_keys:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API auth is enabled but API_AUTH_KEYS is not configured",
        )

    if api_key is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key is required",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    for configured_key in configured_keys:
        if compare_digest(api_key, configured_key):
            key_id = _key_id(configured_key)
            principal = AuthenticatedPrincipal(actor=f"api-key:{key_id}", api_key_id=key_id)
            request.state.principal = principal
            return principal

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid API key",
        headers={"WWW-Authenticate": "ApiKey"},
    )


def principal_from_request(request: Request) -> AuthenticatedPrincipal:
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, AuthenticatedPrincipal):
        return principal
    return AuthenticatedPrincipal(actor="unknown")


def _configured_api_keys(settings: Settings) -> list[str]:
    if settings.api_auth_keys is None:
        return []
    raw_value = settings.api_auth_keys.get_secret_value()
    return [key.strip() for key in raw_value.split(",") if key.strip()]


def _key_id(api_key: str) -> str:
    return sha256(api_key.encode()).hexdigest()[:12]
