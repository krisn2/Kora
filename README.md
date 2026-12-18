# kora (`kora-py`)

Standalone Python voice-AI calling platform for companies and agencies — rebuilt from `kora-main` with **FastAPI**, **Pipecat**, **PyMongo (`AsyncMongoClient`)**, **LangGraph**, **LiteLLM**, **Custom JWT + Argon2id auth**, and a stripped **React + Vite** workspace UI.

No Supabase, no Shopify, no `motor`, and zero paid provider accounts required for Milestone 1 local testing.

---

## Milestone 1 Highlights

- **Custom Auth + Seeded Demo Account** — `PyJWT` access tokens + opaque rotated refresh tokens + `argon2-cffi` (Argon2id) password hashing, with idempotent startup seeding for `demo@kora.local`.
- **Browser Demo Call (Zero External Telephony)** — Full-duplex WebSocket at `/api/voice/test-call` driven by Pipecat + `MockSTTService` + `MockLLMClient` (or optional free-tier Groq/Gemini LLM) + `MockTTSService`, supporting both microphone streaming and simulated-speech text input, live tool calls, barge-in (`clear`), and persistence (`is_test_call=true`).
- **Swappable Storage Layer** — Repository `Protocol` interfaces in `packages/storage` with both `memory` (zero-infra local dev) and `mongo` (`AsyncMongoClient` + optional Redis) backends.
- **Stripped Agency Frontend (`web/`)** — All Shopify, Orders, and Supabase code/dependencies removed; wired to FastAPI auth and `/api/voice/test-call`.

---

## Default Seeded Demo Credentials

Seeded idempotently on every API startup when `SEED_DEMO_USER=true` (default):

| Field | Value |
| --- | --- |
| **Email** | `demo@kora.local` |
| **Password** | `DemoPass123!` |
| **Organization** | `Demo Agency` (`org_demo_agency`, vertical `agency`) |
| **Seeded Agent** | `Inbound Receptionist` (`agency-inbound-receptionist`, enabled) |

On the `/login` page, click **Fill credentials** inside the *Default demo account* card to pre-fill the form.

---

## Windows Local Setup

### Prerequisites
- Python **3.12** (managed in `.venv` via `uv` — workspace uses `.python-version = 3.12`)
- Node.js 20+ and `npm`
- Optional: Docker Desktop (for local MongoDB + Redis + optional Langfuse profile)

### 1. Environment Configuration
```powershell
Copy-Item .env.example .env
```
Key Milestone 1 defaults in `.env.example`:
- `MOCK_PROVIDERS=true` — zero-cost `MockSTT`/`MockLLM`/`MockTTS` pipeline
- `DEMO_LLM_USE_LIVE=false` — set `true` and supply `GROQ_API_KEY` or `GEMINI_API_KEY` to test a live LLM inside browser Demo Calls
- `STORAGE_BACKEND=memory` — instant startup without Docker (switch to `mongo` when running MongoDB)
- `REDIS_URL=` — empty uses in-memory ephemeral stores (set `redis://localhost:6379/0` with Docker)
- `TRACING_ENABLED=false` — set `true` with Langfuse keys to enable OpenTelemetry/Langfuse spans

### 2. Optional Infrastructure (MongoDB + Redis)
```powershell
docker compose up -d mongodb redis
# Optional Langfuse observability stack:
docker compose --profile observability up -d
```

### 3. Run Locally (`dev.ps1`)
```powershell
# FastAPI (single-worker uvicorn) + Vite React dev server
.\dev.ps1 -WithWeb

# Include Docker MongoDB/Redis and Taskiq worker
.\dev.ps1 -WithDocker -WithWorker -WithWeb
```

| Service | Local URL |
| --- | --- |
| React Web App (Vite dev) | `http://localhost:5173` |
| FastAPI API | `http://127.0.0.1:8000` |
| Health check | `http://127.0.0.1:8000/health` |
| OpenAPI docs | `http://127.0.0.1:8000/docs` |

> If you prefer running the built SPA directly from FastAPI, run `npm --prefix web run build` and open `http://127.0.0.1:8000`.

---

## How to Run the Website Demo Call

1. Start the app with `.\dev.ps1 -WithWeb` (or run uvicorn + `npm run dev` in `web/`).
2. Open `http://localhost:5173/login`, click **Fill credentials**, and sign in with `demo@kora.local` / `DemoPass123!`.
3. Click **Start Demo Call** on the dashboard (or navigate to **Agents → Inbound Receptionist → Preview**).
4. Click **Start Demo Call** in the **Voice** tab:
   - **With microphone:** Allow mic access and speak; `MockSTTService` detects energy bursts and triggers `MockLLMClient` → `MockTTSService` audio playback.
   - **Without microphone (or deterministic testing):** Type into the *simulated caller speech* box and click **Send**:
     - `"I want to schedule a consultation"` → triggers `setIntent`
     - `"My email is alice@example.com"` → triggers `captureField` (provenance-checked)
     - `"Goodbye"` → triggers `setDisposition` + `hangUp` and closes the call cleanly
   - Click **Barge in** while the agent is speaking to send an `InterruptionFrame` and emit `clear`.
5. Click **View saved demo call record** (or visit **Calls**) to inspect the persisted `is_test_call=true` transcript, captured facts, and tool calls.

---

## Verification & Test Commands

```powershell
# Backend tests (unit + integration)
.venv\Scripts\pytest.exe

# Lint & strict type check
.venv\Scripts\ruff.exe check .
.venv\Scripts\mypy.exe apps packages

# Frontend type check & production build
npm --prefix web run typecheck
npm --prefix web run build
```

---

## Documentation Index

- [CHANGELOG.md](CHANGELOG.md) — Milestone progress and changes
- [AGENT.md](AGENT.md) — Voice agent loop, prompt compiler, mock providers, tools, barge-in, and state transitions
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Monorepo layout, hot-path vs. async boundaries, storage abstraction, and scaling path
- [docs/API.md](docs/API.md) — REST API specification and schemas
- [docs/PROTOCOLS.md](docs/PROTOCOLS.md) — WebSocket wire protocol for `/api/voice/test-call` and upcoming telephony/outbox contracts

