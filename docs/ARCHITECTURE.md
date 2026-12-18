# Architecture — `kora-py`

This document describes the monorepo layout, runtime boundaries, storage abstractions, concurrency model, and migration seams for scaling `kora-py` from single-process local development to thousands of concurrent voice calls.

---

## 1. Monorepo Layout

```text
D:\kora-py
├── apps/
│   ├── api/                    # FastAPI REST + WebSocket voice gateway (kora_api)
│   │   └── src/kora_api/
│   │       ├── auth/           # PyJWT, Argon2id hashing, deps, /api/auth/*
│   │       ├── routes/         # app_routes, admin_routes, leads_ingest, voice_routes, ws
│   │       ├── main.py         # App factory, lifespan, draining, SPA fallback
│   │       └── seed_templates.py
│   └── worker/                 # Taskiq async worker + periodic sweeps (kora_worker)
├── packages/
│   ├── shared/                 # Pure Pydantic v2 models, Settings, enums, E.164 validation
│   ├── storage/                # Protocol interfaces + Mongo (AsyncMongoClient), Redis, Memory
│   ├── compliance/             # DNC, calling windows, consent, opt-out, GDPR, audit trail
│   ├── providers/              # STT/TTS/LLM/CRM/Calendar interfaces, mocks, LiteLLM, serializers
│   ├── voice_engine/           # Pipecat pipeline, prompt compiler, tools, barge-in, provenance, hotpath/
│   └── workflows/              # LangGraph engine, preview walker, AI workflow drafter
├── web/                        # React 19 + Vite + Tailwind v4 agency dashboard (no Shopify/Supabase)
├── tests/
│   ├── unit/                   # Fast isolated tests (auth, compliance, barge-in, provenance, hotpath)
│   └── integration/            # FastAPI + WebSocket E2E mock call loop + workflow tracing
├── docs/                       # ARCHITECTURE.md, API.md, PROTOCOLS.md
├── AGENT.md                    # Voice agent loop, prompt compiler, tools, state transitions
├── docker-compose.yml          # MongoDB 8, Redis 7, optional Langfuse observability profile
└── dev.ps1                     # Windows local dev runner
```

---

## 2. Hot Path vs. Async Worker / LangGraph Boundaries

```mermaid
flowchart LR
    Browser["Browser UI (React/Vite)"] -->|REST + JWT| API["FastAPI (apps/api)"]
    Browser -->|WS /api/voice/test-call| Pipeline["Pipecat Hot Path (voice_engine)"]
    PSTN["Telephony Carriers (Milestone 2+)"] -->|WS /api/voice/stream/{provider}| Pipeline

    Pipeline --> Audio["AudioDenoiseProcessor (hotpath/)"]
    Audio --> STT["STTService (Mock / Deepgram / Sarvam)"]
    STT --> Barge["BargeInTurnProcessor"]
    Barge --> Agent["VoiceAgentProcessor (LLM + Tools)"]
    Agent --> TTS["TTSService (Mock / Cartesia / ElevenLabs)"]
    TTS --> Serializer["FrameSerializer (Browser / Twilio / Plivo / Exotel)"]

    API --> Storage["StorageBundle Protocols"]
    Pipeline --> Storage
    Worker["Taskiq Worker (apps/worker)"] --> Storage
    Worker --> LG["LangGraph Workflow Engine (workflows)"]
    LG --> Outbox["Webhook Outbox & Scheduled Calls"]
```

- **Hot Path (latency-critical, bounded per call):**
  - Lives strictly inside `packages/voice_engine` and `apps/api/src/kora_api/routes/ws.py`.
  - One `PipelineWorker` per WebSocket connection with no blocking DB/HTTP calls inside audio frame loops.
  - All outbound tool execution runs under an explicit `_TOOL_TIMEOUT_SECONDS = 8.0` timeout inside `VoiceToolExecutor`.
  - Call transcripts, tool calls, and call health are persisted asynchronously via `StorageBundle` callbacks.
- **Control Plane & Async Plane (off the audio path):**
  - REST CRUD (`/api/app/*`, `/api/admin/*`, `/api/auth/*`, `/api/leads/ingest`) executes in FastAPI handlers.
  - Multi-step outbound sequences, retry waits, conditional splits, DNC/window checks, and webhook outbox retries run in `apps/worker` via Taskiq + `LangGraphWorkflowEngine`.

---

## 3. Repository & Storage Abstraction

No driver type (`pymongo`, `redis`) leaks above `packages/storage`. All code imports `StorageBundle` and `Protocol` interfaces from `kora_storage.protocols`:

| Domain | Protocol(s) | Local Dev (`memory`) | Production (`mongo` + `redis`) |
| --- | --- | --- | --- |
| Auth & Tenancy | `UserRepository`, `OrgRepository` | `Memory*` | `Mongo*` (`AsyncMongoClient`, zero `motor`) |
| Agents & Numbers | `AgentRepository` | `MemoryAgentRepository` | `MongoAgentRepository` |
| Calls & Memory | `CallRepository` | `MemoryCallRepository` | `MongoCallRepository` |
| Compliance | `ComplianceRepository` | `MemoryComplianceRepository` | `MongoComplianceRepository` |
| Leads & KB | `LeadRepository`, `KnowledgeBaseRepository` | `Memory*` | `Mongo*` |
| Workflows & Outbox | `WorkflowRepository`, `WebhookOutboxRepository` | `Memory*` | `Mongo*` |
| Ephemeral State | `CallSessionStore`, `TtsAudioCache`, `RateLimiter`, `OneTimeTokenStore` | `Memory*` (TTL dicts) | `Redis*` (`redis.asyncio`) |

**Swappability:** Moving any domain to Postgres or DynamoDB later requires implementing the corresponding `Protocol` in `packages/storage` and updating `factory.py` — zero changes to `apps/api`, `voice_engine`, or `workflows`.

---

## 4. Redis / In-Memory State Design

- **`CallSessionStore`** — Stores active call metadata (`call_sid`, `org_id`, `direction`, `workflow_run_id`) with default 3600s TTL so webhook callbacks can correlate across stateless API replicas.
- **`OneTimeTokenStore`** — Stores short-lived browser test-call tokens (`tct_*`, 120s TTL) consumed atomically on WebSocket upgrade (`consume()` deletes on read).
- **`RateLimiter`** — Fixed/sliding window limiter keyed by `{org_id}:test-call` (10 requests / 60s).
- **`TtsAudioCache`** — Byte cache for repeated greetings/disclosures (24h TTL).

When `REDIS_URL` is empty, `factory.py` automatically falls back to in-memory implementations for zero-infra Windows development.

---

## 5. Graceful Draining & Horizontal Scaling Path

1. **Single-worker local dev:** `dev.ps1` runs `uvicorn` with 1 worker and `STORAGE_BACKEND=memory` (or local Docker MongoDB/Redis).
2. **Multi-replica API scaling:**
   - Enable `STORAGE_BACKEND=mongo` and `REDIS_URL=redis://...` so auth, rate limits, one-time WS tokens, and call sessions are shared across pods.
   - `POST /internal/drain` flips `app.state.is_draining = True`:
     - `GET /health/ready` returns `503 Service Unavailable` so load balancers stop routing new traffic.
     - New WebSocket connections close with `1013 Server is draining`.
     - Existing active calls finish naturally while `active_calls` drains to `0`.
   - Separate `apps/worker` replicas consume Taskiq jobs, advance due `WorkflowRun`s with optimistic `version` locking, and retry due `WebhookOutboxItem`s.
3. **Thousands of concurrent calls:**
   - Pin voice media pods to dedicated CPU pools (stateless horizontal scaling by concurrent WebSocket count).
   - Offload STT/TTS/LLM streaming to provider edge regions.
   - Promote KB vector search to MongoDB Atlas Vector Search or a dedicated vector index behind `KnowledgeBaseRepository`.
   - Replace in-process hot-path DSP if CPU profiling shows Python overhead (see below).

---

## 6. Future Rust `hotpath/` Migration Seams

`packages/voice_engine/src/kora_voice_engine/hotpath/` isolates pure, allocation-light audio DSP and codec routines behind narrow byte-in/byte-out interfaces:
- `WindHighPassFilter.apply_pcm16(audio: bytes) -> bytes`
- `RollingNoiseFilter.apply_pcm16(audio: bytes) -> bytes`
- `mulaw.py` PCM16 ↔ G.711 μ-law utilities and tone generation

These functions have zero I/O, zero Pydantic, and zero asyncio dependencies, making them clean drop-in candidates for PyO3 / Maturin Rust extensions if per-core audio frame throughput becomes a bottleneck at high concurrency.

