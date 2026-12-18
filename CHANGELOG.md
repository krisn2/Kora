# Changelog

All notable changes to `kora-py` are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Planned (Milestone 2+)
- Real telephony carrier wiring and webhook verification (Twilio, Plivo, Exotel)
- Production STT/TTS adapters (Deepgram, Cartesia, ElevenLabs, Sarvam)
- Persistent webhook outbox delivery and retry alerting in live worker mode
- Full Langfuse observability rollout and load-testing benchmarks

---

## [0.1.0] — Milestone 1 (2026-12-18)

### Added
- **Python 3.12 `uv` Workspace Scaffold**:
  - `apps/api` (FastAPI + uvicorn + WebSocket voice routes)
  - `apps/worker` (Taskiq background worker + sweeps)
  - `packages/shared` (Pydantic v2 domain models, config, enums, validation)
  - `packages/storage` (`Protocol` repository interfaces, `AsyncMongoClient` MongoDB backend, Redis state store, and zero-infra in-memory fallback)
  - `packages/compliance` (DNC, calling windows, consent, opt-out, GDPR helpers, audit trail)
  - `packages/providers` (`MockSTTService`, `MockLLMClient`, `MockTTSService`, `LiteLLMClient`, telephony serializers, CRM/calendar adapters)
  - `packages/voice_engine` (Pipecat pipeline, prompt compiler, barge-in gate, turn detection, provenance-checked tool registry, hot-path audio filters, call health classifier)
  - `packages/workflows` (LangGraph runner, preview walker, AI draft scaffold)
- **Custom Auth & Idempotent Demo Seeding**:
  - `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`, `GET /api/auth/me` using `PyJWT` + `argon2-cffi` (Argon2id) and hashed opaque refresh tokens.
  - Idempotent startup seed for `demo@kora.local` / `DemoPass123!`, org `Demo Agency` (`org_demo_agency`), `org_members` owner link, and enabled `Inbound Receptionist` (`agency-inbound-receptionist`) agent config.
- **Browser Demo Call End-to-End (`/api/voice/test-call`)**:
  - Short-lived one-time token issuance via `POST /api/app/agent-configs/{template_key}/test-call-token`.
  - Full-duplex WebSocket pipeline using `BrowserTestCallSerializer` + Pipecat + `MockSTTService` / `MockLLMClient` / `MockTTSService` (plus optional `DEMO_LLM_USE_LIVE=true` toggle for Groq/Gemini keys).
  - Mic-optional **simulated caller speech** text input fallback, **Barge in** button, live streamed `tool_call` events (`captureField`, `setIntent`, `setDisposition`, `transferToHuman`, `hangUp`), and `clear` playback interruption.
  - Persistence of Demo Calls as `CallRecord` with `is_test_call=true`, `provider="browser-sandbox"`, `duration_seconds`, transcripts, tool calls, captured state, and call health classification, with `Demo` badge in Calls UI and direct link from the drawer.
- **Health Endpoint**: Added `GET /health` alongside `/health/live` and `/health/ready`.
- **Developer Environment & Scripts**:
  - `docker-compose.yml` with MongoDB 8, Redis 7, and optional `observability` profile (Langfuse v2 + Postgres 16).
  - `.env.example` defaulting to `MOCK_PROVIDERS=true`, `DEMO_LLM_USE_LIVE=false`, `TRACING_ENABLED=false`, and `STORAGE_BACKEND=memory`.
  - `dev.ps1` Windows launcher supporting both `uv` and direct `.venv\Scripts\uvicorn.exe`.
- **Living Core Documentation**: Created `README.md`, `CHANGELOG.md`, `AGENT.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, and `docs/PROTOCOLS.md`.

### Changed
- **Frontend (`web/`)**:
  - Added one-click **Fill credentials** demo helper on `/login`.
  - Updated `useVoiceTestCall` and `PreviewDrawer` for mic-optional fallback, simulated-speech input, live tool call rendering, barge-in action, and link to saved demo call record.
  - Added `Demo` badge on `/app/calls` and `/app/calls/:id` for `is_test_call=true`.
  - Added **Start Demo Call** quick action on Dashboard home.
  - Updated `vite-env.d.ts` to declare `VITE_API_URL` and removed stale Supabase comments.

### Removed
- Stripped all Shopify, Orders, and Supabase code, routes, templates, and dependencies from both backend and frontend.
- Replaced `motor` with PyMongo's native `AsyncMongoClient`.

### Fixed
- Fixed `OrgAgentConfig.enabled_tools` → `OrgAgentConfig.tools_enabled` attribute mismatch in `apps/api/src/kora_api/routes/ws.py`.
- Fixed `estimated_cost_cents` → `estimated_cost_usd_cents` mismatch in `ws.py`, `calls.tsx`, and `call-detail.tsx`.
- Fixed `PipelineParams(allow_interruptions=True)` call incompatible with the installed Pipecat version.
- Resolved all 73 strict `mypy` errors across `providers`, `voice_engine`, `workflows`, and `api`.

