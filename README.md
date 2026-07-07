# WeChat Publisher Agent

Agent backend for researching, drafting, reviewing, and publishing WeChat Official Account articles.

The first implementation slice focuses on the official WeChat API path:
- Load runtime settings from environment variables.
- Validate article data with Pydantic.
- Build WeChat draft payloads.
- Request `access_token`, create drafts, submit drafts for publishing, and poll publish status.
- Expose a minimal FastAPI boundary.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
python -m uvicorn wechat_agent.api.app:create_app --factory --reload
```

Run tests:

```powershell
$env:PYTHONPATH="src"
python -m pytest
```

## Safety Defaults

Publishing is blocked unless `human_reviewed=true` when `HUMAN_REVIEW_REQUIRED=true`.
Keep `WECHAT_APP_ID` and `WECHAT_APP_SECRET` in `.env` or a secret manager.

## Documentation Sources

- FastAPI larger applications and APIRouter: https://fastapi.tiangolo.com/tutorial/bigger-applications/
- Pydantic settings: https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/
- HTTPX async client and timeouts: https://www.python-httpx.org/api/
- Playwright CDP fallback, planned later: https://playwright.dev/docs/api/class-browsertype
