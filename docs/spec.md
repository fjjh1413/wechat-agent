# Spec: WeChat Publisher Agent

## Objective
Build an agent tool that can gather information, draft high-quality WeChat Official Account articles, prepare media assets, create WeChat drafts, and publish reviewed content through the official WeChat API.

The MVP optimizes for a safe publishing path:
- Use official WeChat API endpoints as the primary publishing mechanism.
- Keep a human review gate before publishing.
- Make model and search providers replaceable.
- Keep browser automation as an opt-in fallback, not the core path.

## Tech Stack
- Python 3.12+ application code. Current local interpreter: Python 3.14.2.
- FastAPI for backend API routing.
- Pydantic and pydantic-settings for request schemas and environment configuration.
- HTTPX for async HTTP calls to WeChat API.
- markdown-it-py, nh3, and BeautifulSoup for Markdown/HTML rendering, sanitization, and
  WeChat-compatible article formatting.
- LangGraph for durable agent workflow orchestration.
- LiteLLM planned as the model provider gateway.
- PostgreSQL for production persistence.
- Celery with Redis broker/result backend for async jobs.

## Commands
Create environment:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Run API:
```powershell
python -m uvicorn wechat_agent.api.app:create_app --factory --reload
```

Run tests:
```powershell
$env:PYTHONPATH="src"
python -m pytest
```

Format and lint:
```powershell
python -m ruff check .
python -m ruff format .
```

## Project Structure
```text
docs/                         Project specs and architecture notes
src/wechat_agent/api/          FastAPI application and routers
src/wechat_agent/agent/        Agent workflow, model client, and draft generation boundary
src/wechat_agent/persistence/  SQLAlchemy models, session factory, and repositories
src/wechat_agent/research/     Search provider adapters, source scoring, and deduplication
src/wechat_agent/wechat/       Official WeChat API client and payload builders
src/wechat_agent/config.py     Runtime settings
src/wechat_agent/domain.py     Shared Pydantic schemas
tests/                         Unit tests for core behavior
```

## Code Style
Prefer explicit typed objects at module boundaries. Keep network clients injectable for tests.

```python
async def create_draft(
    self,
    access_token: str,
    articles: Sequence[WeChatDraftArticle],
) -> str:
    payload = build_draft_payload(articles)
    data = await self._post_json("/cgi-bin/draft/add", access_token, payload)
    return str(data["media_id"])
```

## Testing Strategy
- Unit tests for payload construction, validation, and WeChat API response handling.
- Unit tests for Markdown/HTML media formatting, body image upload replacement, cover thumb upload,
  and complete draft payload generation.
- Unit tests for the WeChat publisher's publish-time media preparation before `draft/add`.
- Unit tests for quality gates: fact support, citation coverage, similarity risk, and platform-risk
  terms.
- Unit tests for review audit records, approval, rejection, editing, locking, and publish gates.
- Unit tests for persistence models and repository round trips.
- Unit tests for job status transition rules and paginated repository listing.
- Unit tests for structured article generation with a fake LLM client.
- Unit tests for the synchronous article workflow runner.
- Unit tests for the LangGraph workflow state graph, step checkpointing, and recovery from a
  saved intermediate result.
- Unit tests for Celery queue enqueueing, eager task execution, and retry behavior.
- Unit tests for search provider request payloads, source scoring, and deduplication.
- API route tests use FastAPI dependency overrides to avoid real model calls.
- Integration-style API route tests cover persisted job creation, listing, lookup, and status updates.
- Integration-style API route tests cover running a persisted job through research and drafting.
- Integration-style API route tests cover creating a topic-only search-to-draft job and returning
  the persisted draft with deduplicated sources.
- Integration-style API route tests cover queueing persisted jobs without running inline.
- Browser tests only when the Playwright fallback path is implemented.

## Boundaries
- Always: keep publishing behind explicit review unless configured otherwise.
- Always: keep secrets in environment variables, never in source files.
- Always: mock external WeChat calls in tests.
- Ask first: changing the selected model provider strategy.
- Ask first: enabling browser automation that controls the logged-in Chrome account and clicks Save.
- Never: bypass WeChat platform limits or attempt to defeat verification/risk controls.
- Never: commit `.env`, credentials, cookies, or browser profiles.

## Success Criteria
- A developer can start the API locally.
- The database schema can be created through Alembic migrations.
- The persistence layer can store jobs, articles, sources, publication records, and model call logs.
- The persistence layer can store workflow step checkpoints for recovery and auditability.
- Jobs have a validated lifecycle and invalid state jumps are rejected.
- The API can create, list, retrieve, and advance persisted jobs.
- The API can run a job through the LangGraph workflow:
  `research -> draft -> quality_check -> review -> publish`.
- The quality node persists checker evidence and moves failing content to `needs_revision` instead
  of publishing or marking the workflow as a system failure.
- Articles must be approved and locked against the current content hash before the workflow can
  publish them.
- The API can accept only a topic, automatically search sources, deduplicate and score them,
  draft an article, persist the result, and return the draft with its source list.
- Failed or interrupted workflow runs can reuse saved step checkpoints on retry when the run input
  signature matches.
- The API can enqueue a created job into Celery and return a task id.
- The worker can execute queued jobs, retry transient failures, and submit reviewed articles to WeChat.
- The API can retrieve normalized source documents through Tavily, Firecrawl, or Exa.
- Duplicate source URLs are collapsed before sources are sent to drafting.
- The API can generate a structured WeChat article draft from topic, sources, and a chosen model.
- The code can create a valid WeChat draft payload from structured article data.
- The media pipeline can convert Markdown/HTML into sanitized WeChat-compatible HTML, upload body
  images through `uploadimg`, upload a cover as `thumb`, and return a complete article payload.
- The WeChat publisher automatically runs the media pipeline before creating and publishing drafts.
- The WeChat client can cache tokens, create drafts, submit drafts for publishing, poll publish
  status, classify WeChat API errors, retry transient failures, and avoid retrying permission or
  content-risk blocking failures.
- The Chrome fallback can connect over CDP, fill the WeChat editor, dry-run by default, save only
  when explicitly allowed, and stop for captcha/login/risk-control markers with `manual_required`.
- Tests prove payload, source retrieval, article generation, route boundary, and API error handling behavior.

## Open Questions
- Which Official Account type and API permissions are available?
- Should production use Celery first or go straight to Temporal?
- Which model providers should be enabled first in LiteLLM?
