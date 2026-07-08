# Production Implementation Plan

## Phase 0: Launch Blockers
- [x] API authentication and operation audit logs.
- [x] Production secret/config validation and sanitized errors.
- [x] Real WeChat API smoke test and Chrome dry-run smoke test.

## Phase 1: Product Console
- [x] Job/source/draft list views.
- [x] Draft preview/editing.
- [x] Quality report, review, lock, and publish controls.

## Phase 2: Operations
- [x] Structured logs, request IDs, cost reporting, and failure reports.
- [ ] Docker API/Worker images and one-command local stack.
- [ ] CI checks for lint, type checking, tests, migrations, and smoke-test hooks.

## Phase 3: Quality Upgrade
- [ ] LLM-assisted claim extraction and source-grounded fact verification.
- [ ] Citation mapping from article claims to source records.
- [ ] Similarity checks against source material and historical articles.
- [ ] Maintained platform-risk rule sets with severity and exemption workflow.

## Current Execution Order
1. Harden production configuration and API error surfaces.
2. Add smoke-test commands for WeChat API and Chrome fallback in dry-run mode.
3. Build the frontend console around the existing workflow APIs.
4. Add request logs, traces, cost reporting, and failure reports.
5. Package API, worker, Redis, and PostgreSQL with Docker and CI gates.
