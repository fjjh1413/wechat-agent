# WeChat Publisher Agent

Agent backend for researching, drafting, reviewing, and publishing WeChat Official Account articles.

The first implementation slice focuses on the official WeChat API path:
- Load runtime settings from environment variables.
- Validate article data with Pydantic.
- Persist jobs, articles, sources, publication records, and model calls with SQLAlchemy.
- Retrieve research sources through Tavily, Firecrawl, or Exa.
- Generate structured WeChat article drafts with a switchable model client.
- Run deterministic quality gates for fact support, citation coverage, similarity, and platform risk.
- Build WeChat draft payloads.
- Prepare article HTML, body images, and cover thumbs before WeChat draft submission.
- Cache `access_token`, create drafts, submit drafts for publishing, poll publish status, and
  classify retryable WeChat errors.
- Fall back to a Playwright-controlled Chrome editor draft flow when draft API permission is missing.
- Expose a minimal FastAPI boundary.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
(Get-Content .env) -replace 'API_AUTH_KEYS=""', 'API_AUTH_KEYS="dev-local-key"' | Set-Content .env
python -m uvicorn wechat_agent.api.app:create_app --factory --reload
```

Run tests:

```powershell
$env:PYTHONPATH="src"
python -m pytest
```

Run database migrations:

```powershell
python -m alembic upgrade head
python -m alembic downgrade -1
```

Run Redis and the Celery worker:

```powershell
docker run -d -p 6379:6379 --name wechat-agent-redis redis:7
python -m celery -A wechat_agent.worker.celery_app:celery_app worker --loglevel=INFO
```

Run the frontend console:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173` and enter the API key configured in `API_AUTH_KEYS`. The Vite dev
server proxies `/api` to `http://127.0.0.1:8000`.

Frontend checks:

```powershell
npm run lint
npm run test
npm run build
```

Run the full local stack with Docker:

```powershell
.\scripts\start.ps1
```

The compose stack starts PostgreSQL, Redis, the FastAPI API, a Celery worker, and the frontend at
`http://127.0.0.1:5173`. The local compose API key is `dev-local-key`.

Run all local checks:

```powershell
.\scripts\check.ps1
```

Run an isolated Docker runtime smoke test:

```powershell
.\scripts\docker-smoke.ps1
```

The Docker smoke script uses `COMPOSE_PROJECT_NAME=wechat-agent-smoke` and isolated host ports
`18000`, `15173`, `15432`, and `16379`. It starts PostgreSQL, Redis, the API, worker, and frontend,
verifies the API and frontend, runs the config and mock WeChat smoke checks inside the API
container, then removes only the smoke stack and its isolated volumes. Docker Desktop must be
running first.

Run deployment smoke checks:

```powershell
python -m wechat_agent.smoke config
python -m wechat_agent.smoke wechat-api --mode mock
python -m wechat_agent.smoke wechat-api --mode real
python -m wechat_agent.smoke chrome-dry-run
```

The installed console entry point is equivalent:

```powershell
wechat-agent-smoke wechat-api --mode mock
```

## Operations And Observability

Every API response includes `X-Request-ID`. If the caller does not provide one, the API generates
one and also stores it on audit log records. Request middleware emits structured log events with
method, path, status code, request id, and latency.

The protected endpoint `GET /observability/summary` returns job counts by status, recent failed or
needs-revision jobs, and model call counts/tokens/cost totals:

```powershell
Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/observability/summary" `
  -Headers $headers
```

## Safety Defaults

API authentication is enabled by default for every route except `/health`. Configure
`API_AUTH_KEYS` as a comma-separated list of secrets and send one of them in the `X-API-Key`
header. Protected write operations record an audit log with the hashed key id, request metadata,
action, resource type, and resource id. Startup rejects `API_AUTH_ENABLED=false` outside
`local` and `test` environments.

When `ENVIRONMENT` is not `local` or `test`, startup also requires production-grade configuration:
`API_AUTH_KEYS` entries must be at least 32 characters, `DATABASE_URL` must not use the default
local credentials, `WECHAT_APP_ID` and `WECHAT_APP_SECRET` must be present, and the configured
`DEFAULT_SEARCH_PROVIDER` must have its API key. Unexpected server errors return a generic
`Internal server error` response while details stay in logs; known external API error payloads are
redacted before being returned.
Production startup also requires security headers and API rate limiting to remain enabled. Public
FastAPI docs are disabled outside `local` and `test`. Responses include CSP, frame denial,
`nosniff`, referrer, and permissions-policy headers; enable `SECURITY_HSTS_ENABLED=true` only when
the service is actually served through HTTPS. The built-in rate limiter is process-local and
intended as a conservative default; multi-instance production deployments should place an external
gateway or Redis-backed limiter in front of the API.

Publishing through the workflow is blocked unless the persisted article is both `approved` and
`locked`. The legacy `human_reviewed` request flag is not treated as approval. Direct
`POST /wechat/drafts` can create a WeChat draft, but it cannot publish.
Keep `WECHAT_APP_ID` and `WECHAT_APP_SECRET` in `.env` or a secret manager.
The official API path caches `access_token` in process with a refresh margin and only retries
transient WeChat failures such as expired tokens, rate limits, system-busy responses, and HTTP 5xx.
Permission errors and content-risk errors are surfaced as blocking failures instead of being
retried by the Worker.
The browser fallback is disabled by default and never clicks Save unless
`WECHAT_BROWSER_ALLOW_SAVE=true`.

## Manage Jobs

`POST /jobs` creates a persisted workflow job. Jobs start in `created` and move through
`researching`, `drafting`, `reviewing`, `approved`, `publishing`, then `published`.
Quality failures move the job to `needs_revision`.
Jobs can also move to `failed` from any non-terminal state.

```powershell
$headers = @{"X-API-Key" = "dev-local-key"}
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/jobs" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "topic": "AI publishing workflow",
    "model": "openai/gpt-5-mini",
    "search_provider": "tavily"
  }'
```

List jobs with pagination and optional status filtering:

```powershell
Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/jobs?status=created&page=1&page_size=20" `
  -Headers $headers
```

Advance a job status:

```powershell
Invoke-RestMethod -Method Patch `
  -Uri "http://127.0.0.1:8000/jobs/{job_id}/status" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{"status": "researching"}'
```

Invalid status jumps return `409 Conflict`.

Create a search-to-draft job from a topic only:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/jobs/auto-drafts" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{"topic": "AI agent workflow publishing"}'
```

The API creates a job, searches with the configured provider, deduplicates and scores sources,
runs the LangGraph drafting workflow, persists the article and sources, and returns the draft plus
the source list. `DEFAULT_THUMB_MEDIA_ID` supplies the cover media id for this topic-only path.
Replace it with a real WeChat media id before using the resulting draft for official publishing.

Run a job through the first workflow slice:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/jobs/{job_id}/runs" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "thumb_media_id": "cover-media-id",
    "author": "Codex",
    "research_queries": ["AI workflow latest"],
    "research_max_results": 5
  }'
```

The workflow is a LangGraph state graph:
`research -> draft -> quality_check -> review -> publish`. Each completed node writes a
`workflow_checkpoints` record with its intermediate payload and run signature, so rerunning a failed
or interrupted job with the same input can reuse completed steps instead of calling the same provider
again. Without `publish=true`, the publish node records a skipped checkpoint and leaves the job in
`reviewing` for human approval. If quality checks fail, the workflow records checker evidence and
stops at `needs_revision` instead of continuing to review or publish.

Queue the same workflow for background execution:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/jobs/{job_id}/tasks" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "thumb_media_id": "cover-media-id",
    "research_queries": ["AI workflow latest"],
    "research_max_results": 5
  }'
```

The response returns a Celery `task_id` immediately with `202 Accepted`. The worker uses Redis
for the broker and result backend by default.

## Review And Lock

Approve, reject, edit, and lock actions are persisted in `article_reviews` with a content hash.
Publishing requires the latest approval and lock to match the current article content.

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/articles/{article_id}/reviews" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{"action":"approve","reviewer":"editor@example.com","comment":"Ready"}'

Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/articles/{article_id}/reviews" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{"action":"lock","reviewer":"editor@example.com"}'
```

Editing a reviewed article resets it to `needs_revision` and invalidates the previous approval:

```powershell
Invoke-RestMethod -Method Patch `
  -Uri "http://127.0.0.1:8000/articles/{article_id}" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{"content":"<p>Edited body</p>","reviewer":"writer@example.com"}'
```

## Generate An Article Draft

`POST /articles/drafts` generates a structured `WeChatDraftArticle` from a topic, optional sources, and a selected model. Tests override the generator dependency, so no real model call is made during the test suite.

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/articles/drafts" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "topic": "AI工具进入算账时代",
    "thumb_media_id": "cover-media-id",
    "model": "openai/gpt-5-mini",
    "author": "Codex",
    "target_audience": "普通职场人",
    "sources": []
  }'
```

Model switching is handled by the `model` request field. If omitted, the API uses `DEFAULT_MODEL`.
The default model client calls an OpenAI-compatible `/chat/completions` endpoint with JSON Schema
structured output. Configure it with `LLM_API_KEY` and optionally `LLM_API_BASE`; the older
`LITELLM_API_KEY` and `LITELLM_API_BASE` environment variables are still accepted for local
backward compatibility.

## Prepare Media And Formatting

`WeChatArticleMediaPipeline` converts Markdown or HTML into WeChat-compatible article HTML,
sanitizes unsupported tags and attributes, applies inline styles, uploads local body images through
`media/uploadimg`, uploads a local cover image as a permanent `thumb` material, and returns a
complete `WeChatDraftArticle` that can be passed to `build_draft_payload`.

The real `WeChatPublisher` now runs this pipeline automatically before `draft/add`. Configure the
publish-time media behavior through environment variables:

```powershell
WECHAT_ARTICLE_CONTENT_FORMAT="html"      # html or markdown
WECHAT_ARTICLE_IMAGE_BASE_DIR="assets"    # base directory for relative body image paths
WECHAT_COVER_IMAGE_PATH="assets/cover.jpg" # optional; uploads and binds thumb_media_id
```

If `WECHAT_COVER_IMAGE_PATH` is empty, the article's existing `thumb_media_id` is used.

The publisher follows the official API sequence: fetch/cache token, upload body images with
`media/uploadimg`, upload cover material with `material/add_material`, create the draft with
`draft/add`, optionally submit with `freepublish/submit`, then poll with `freepublish/get`.
`tests/test_wechat_publish_integration.py` runs this sequence against an `httpx.MockTransport`
mock WeChat server.

For production smoke tests, `python -m wechat_agent.smoke wechat-api --mode real` only requests an
access token by default. Creating a real WeChat draft requires `--allow-create-draft`; publishing
requires both `--allow-create-draft` and `--allow-publish`. Querying an existing publish task can be
done with `--publish-id`.

## Chrome Browser Fallback

When the official draft API returns a permission error, `POST /wechat/drafts` can fall back to a
local Chrome session and fill the WeChat Official Account editor. It saves only a draft and does not
publish. The fallback is intentionally opt-in:

```powershell
WECHAT_BROWSER_FALLBACK_ENABLED="true"
WECHAT_BROWSER_CDP_URL="http://127.0.0.1:9222"
WECHAT_BROWSER_ALLOW_SAVE="false" # default dry-run; set true only after manual verification
WECHAT_BROWSER_SCREENSHOT_DIR="artifacts/wechat-browser"
```

Chrome must be running with a remote debugging endpoint. Chrome 136+ requires a non-default
`--user-data-dir` for remote debugging, so use a dedicated automation profile and log in to the
WeChat backend there once:

```powershell
Start-Process "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" `
  -ArgumentList @(
    "--remote-debugging-port=9222",
    "--user-data-dir=$env:LOCALAPPDATA\wechat-agent-chrome-profile"
  )
```

If the automation sees captcha, login, or risk-control markers, it returns
`manual_required=true`, captures a screenshot when configured, and does not click Save. With
`WECHAT_BROWSER_ALLOW_SAVE=false`, the automation fills the editor and returns `status=dry_run`
without saving.

`python -m wechat_agent.smoke chrome-dry-run` always forces `allow_save=false` even if
`WECHAT_BROWSER_ALLOW_SAVE=true`, so it can be used as a local browser smoke check without creating
or modifying a saved draft.

```python
from pathlib import Path

from wechat_agent.wechat.client import WeChatClient
from wechat_agent.wechat.media_pipeline import ArticleMediaInput, WeChatArticleMediaPipeline
from wechat_agent.wechat.payloads import build_draft_payload

async with WeChatClient(app_id="appid", app_secret="secret") as client:
    token = await client.get_access_token()
    pipeline = WeChatArticleMediaPipeline(client)
    article = await pipeline.prepare_article(
        ArticleMediaInput(
            title="AI workflow",
            content="# Heading\n\n![Chart](chart.png)",
            image_base_dir=Path("assets"),
            cover_image_path=Path("assets/cover.jpg"),
        ),
        access_token=token,
    )
    payload = build_draft_payload([article])
```

Remote non-WeChat body image URLs are rejected by default. Download or generate images into a local
asset directory first, then let the pipeline upload them to WeChat and replace the `<img src>`.

To let the API fetch sources before drafting, pass `research_queries` and a provider:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/articles/drafts" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "topic": "AI工具进入算账时代",
    "thumb_media_id": "cover-media-id",
    "research_queries": ["AI subscriptions ROI latest"],
    "research_provider": "tavily",
    "research_max_results": 5
  }'
```

## Retrieve Sources

`POST /research/sources` returns normalized, deduplicated `SourceDocument` objects. Configure at least one provider key first:

```powershell
$env:TAVILY_API_KEY="tvly-..."
$env:FIRECRAWL_API_KEY="fc-..."
$env:EXA_API_KEY="exa-..."
```

Example:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/research/sources" `
  -Headers $headers `
  -ContentType "application/json" `
  -Body '{
    "queries": ["AI agent workflow publishing"],
    "provider": "firecrawl",
    "max_results": 5
  }'
```

## Documentation Sources

- FastAPI larger applications and APIRouter: https://fastapi.tiangolo.com/tutorial/bigger-applications/
- FastAPI dependencies with yield: https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/
- FastAPI dependency overrides for testing: https://fastapi.tiangolo.com/advanced/testing-dependencies/
- FastAPI query parameter validations: https://fastapi.tiangolo.com/tutorial/query-params-str-validations/
- Pydantic settings: https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/
- Pydantic JSON model validation: https://pydantic.dev/docs/validation/latest/concepts/models/
- SQLAlchemy declarative mapping: https://docs.sqlalchemy.org/en/20/orm/mapping_styles.html
- SQLAlchemy session basics: https://docs.sqlalchemy.org/en/20/orm/session_basics.html
- SQLAlchemy SELECT statements: https://docs.sqlalchemy.org/en/20/tutorial/data_select.html
- Alembic autogenerate metadata pattern: https://alembic.sqlalchemy.org/en/latest/autogenerate.html
- Alembic operation reference: https://alembic.sqlalchemy.org/en/latest/ops.html
- Celery first steps, app and worker: https://docs.celeryq.dev/en/stable/getting-started/first-steps-with-celery.html
- Celery configuration reference: https://docs.celeryq.dev/en/stable/userguide/configuration.html
- Celery task retry options: https://docs.celeryq.dev/en/stable/userguide/tasks.html
- LangGraph overview and StateGraph example: https://docs.langchain.com/oss/python/langgraph/overview
- LangGraph persistence concepts: https://docs.langchain.com/oss/python/langgraph/persistence
- LangGraph checkpoint reference: https://reference.langchain.com/python/langgraph/checkpoints/
- markdown-it-py parser usage: https://markdown-it-py.readthedocs.io/en/latest/using.html
- nh3 sanitizer options: https://nh3.readthedocs.io/en/latest/
- HTTPX multipart file upload: https://www.python-httpx.org/quickstart/#sending-multipart-file-uploads
- HTTPX transport retry scope: https://www.python-httpx.org/advanced/transports/
- WeChat media interface reference via wechatpy: https://docs.wechatpy.org/zh-cn/stable/client/media.html
- WeChat SDK token/session behavior reference via wechatpy: https://docs.wechatpy.org/zh_CN/stable/_modules/wechatpy/client.html
- Playwright `connect_over_cdp`: https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp
- Playwright locator fill: https://playwright.dev/python/docs/api/class-locator#locator-fill
- Playwright browser close/disconnect semantics: https://playwright.dev/python/docs/api/class-browser#browser-close
- Chrome remote debugging profile security: https://developer.chrome.com/blog/remote-debugging-port
- OpenAI structured outputs: https://platform.openai.com/docs/guides/structured-outputs
- OpenAI Chat Completions API: https://platform.openai.com/docs/api-reference/chat/create
- HTTPX async client and timeouts: https://www.python-httpx.org/api/
- Tavily Search endpoint and bearer auth: https://docs.tavily.com/documentation/api-reference/endpoint/search
- Tavily API introduction: https://docs.tavily.com/documentation/api-reference/introduction
- Firecrawl Search endpoint: https://docs.firecrawl.dev/api-reference/endpoint/search
- Exa Search endpoint: https://exa.ai/docs/reference/search
- Playwright CDP fallback, planned later: https://playwright.dev/docs/api/class-browsertype
