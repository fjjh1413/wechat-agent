import pytest
from fastapi.testclient import TestClient

from wechat_agent.api.app import create_app, validate_runtime_settings
from wechat_agent.api.errors import sanitize_error_payload, sanitize_error_text
from wechat_agent.api.routes import _wechat_error_detail
from wechat_agent.config import Settings
from wechat_agent.wechat.client import WeChatAPIError, WeChatErrorCategory


def test_production_runtime_rejects_missing_required_configuration() -> None:
    settings = Settings(
        environment="production",
        api_auth_enabled=True,
        api_auth_keys="short-secret",
    )

    with pytest.raises(RuntimeError) as exc_info:
        validate_runtime_settings(settings)

    message = str(exc_info.value)
    assert "API_AUTH_KEYS entries must be at least 32 characters" in message
    assert "DATABASE_URL must not use the default local development credentials" in message
    assert "WECHAT_APP_ID and WECHAT_APP_SECRET are required" in message
    assert "TAVILY_API_KEY is required" in message


def test_production_runtime_accepts_complete_required_configuration() -> None:
    validate_runtime_settings(
        Settings(
            environment="production",
            api_auth_enabled=True,
            api_auth_keys="a" * 32,
            database_url="postgresql+psycopg://prod_user:prod_password@db:5432/wechat_agent",
            wechat_app_id="wx-app-id",
            wechat_app_secret="s" * 32,
            default_search_provider="exa",
            exa_api_key="e" * 32,
        )
    )


def test_unhandled_api_errors_return_sanitized_generic_response() -> None:
    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret=raw-secret access_token=raw-token")

    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}


def test_error_sanitizer_redacts_sensitive_text_and_payload_values() -> None:
    message = sanitize_error_text(
        'request failed: access_token="token-value" Authorization: Bearer abc.def.ghi'
    )
    payload = sanitize_error_payload(
        {
            "access_token": "token-value",
            "nested": {"body": '{"secret":"secret-value","api_key":"key-value"}'},
        }
    )

    assert "token-value" not in message
    assert "abc.def.ghi" not in message
    assert payload["access_token"] == "[REDACTED]"
    assert "secret-value" not in payload["nested"]["body"]
    assert "key-value" not in payload["nested"]["body"]


def test_wechat_error_detail_redacts_sensitive_payload() -> None:
    detail = _wechat_error_detail(
        WeChatAPIError(
            "WeChat failed with secret=raw-secret",
            errcode=40001,
            payload={
                "errmsg": 'invalid credential, access_token="raw-token"',
                "access_token": "raw-token",
            },
            category=WeChatErrorCategory.TOKEN_EXPIRED,
            retriable=True,
            status_code=200,
        )
    )

    assert "raw-secret" not in detail["message"]
    assert detail["payload"]["access_token"] == "[REDACTED]"
    assert "raw-token" not in detail["payload"]["errmsg"]
