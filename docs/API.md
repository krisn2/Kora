# REST API Specification — `kora-py`

Base URL (local dev): `http://127.0.0.1:8000` (proxied from Vite at `http://localhost:5173/api/*`).

---

## Authentication Conventions

| Scope | Header | Notes |
| --- | --- | --- |
| User workspace (`/api/app/*`, `/api/auth/me`) | `Authorization: Bearer <access_token>` | Short-lived HS256 JWT (`JWT_ACCESS_TTL_SECONDS`, default `900`s) |
| Lead ingest (`/api/leads/ingest`) | `X-API-Key: <wkl_...>` (or `Bearer <wkl_...>`) | Hashed SHA-256 lookup against `lead_api_keys` |
| Admin ops (`/api/admin/*`, `/api/voice/calls/outbound`) | `X-Admin-Key: <key>` | Matches `ADMIN_API_KEY` or hashed `admin_keys` |
| WebSocket test call (`/api/voice/test-call`) | `?token=<tct_...>` query param | One-time 120s token minted via authenticated POST |

Common error format (FastAPI default):
```json
{ "detail": "Human-readable error message or structured object" }
```

Standard HTTP status codes: `400` bad request, `401` unauthorized/expired token, `403` compliance gate blocked, `404` resource not found (or wrong org), `409` conflict (duplicate email), `422` validation/E.164/regulated field blocked, `429` rate limit exceeded, `503` server draining.

---

## Health & Internal

### `GET /health`
Returns combined runtime status (public).
```json
{
  "status": "ok",
  "backend": "memory",
  "mock_providers": true,
  "active_calls": 0
}
```

### `GET /health/live`
Liveness probe → `200 { "status": "alive" }`.

### `GET /health/ready`
Readiness probe → `200 { "status": "ready", "active_calls": 0, "mock_providers": true }` or `503 { "status": "draining" }` during shutdown drain.

### `POST /internal/drain`
Begins graceful draining → `200 { "draining": true, "active_calls": 0 }`.

---

## Auth (`/api/auth/*`)

### `POST /api/auth/register`
Creates a user, organization (`vertical="agency"`), owner membership, and returns a token pair (`201 Created`).
- **Request:**
```json
{
  "email": "owner@example.com",
  "password": "StrongPassword123!",
  "full_name": "Alex Taylor",
  "org_name": "Acme Agency"
}
```
- **Response (`201`):**
```json
{
  "access_token": "<jwt>",
  "refresh_token": "wkr_...",
  "token_type": "bearer",
  "expires_in": 900,
  "user": { "id": "usr_...", "email": "owner@example.com", "full_name": "Alex Taylor" },
  "org_id": "org_..."
}
```
- **Errors:** `409` email already exists, `422` invalid email or password `< 8` chars.

### `POST /api/auth/login`
Verifies Argon2id password hash and issues a new token pair (`200 OK`).
- **Seeded demo login:** `demo@kora.local` / `DemoPass123!`
- **Request:** `{ "email": "demo@kora.local", "password": "DemoPass123!" }`
- **Response:** Same `TokenResponse` schema as `/register`.
- **Errors:** `401` invalid email or password.

### `POST /api/auth/refresh`
Rotates an active opaque refresh token (`200 OK`). Old token is immediately revoked.
- **Request:** `{ "refresh_token": "wkr_..." }`
- **Response:** Same `TokenResponse` schema.
- **Errors:** `401` invalid, revoked, or expired refresh token.

### `POST /api/auth/logout`
Revokes the supplied refresh token (`204 No Content`).
- **Request:** `{ "refresh_token": "wkr_..." }`

### `GET /api/auth/me`
Requires Bearer JWT. Returns current user, role, org ID, and onboarding flag.
```json
{
  "user": { "id": "usr_demo_agency", "email": "demo@kora.local" },
  "role": "owner",
  "org_id": "org_demo_agency",
  "needs_onboarding": false
}
```

---

## Workspace App (`/api/app/*`) — Bearer JWT, Org-Scoped

### Org & Settings
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/app/me` | User, role, `needsOnboarding`, and full `org` document |
| `PATCH` | `/api/app/settings` | Update `name`, `timezone`, `country_code`, `currency`, `webhook_url`, `human_transfer_number` (E.164 validated), `telephony_provider` |
| `POST` | `/api/app/org/close` | Mark organization status as `closed` |
| `POST` | `/api/app/webhooks/test` | Enqueue a `webhook.test` item in `webhook_outbox` (`400` if no `webhook_url`) |
| `GET` | `/api/app/onboarding` | Get onboarding checklist state |
| `PATCH` | `/api/app/onboarding` | Update `steps` / `dismissed` |

### Agents & Browser Demo Call Token
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/app/agent-configs` | List agency agent templates merged with org overrides |
| `PUT` | `/api/app/agent-configs/{template_key}` | Upsert org agent config (`tools_enabled`, `persona_prompt`, `greeting_line`, `guardrails`, voice/LLM settings) |
| `POST` | `/api/app/agent-configs/{template_key}/compiled-prompt` | Return `{ "compiledPrompt": "..." }` from `compose_system_prompt` |
| `POST` | `/api/app/agent-configs/{template_key}/test-chat` | Single-turn text sandbox (`{ messages, persona_prompt? }` → `{ reply, usage }`) |
| `POST` | `/api/app/agent-configs/{template_key}/test-call-token` | Mint one-time WS token for `/api/voice/test-call` (rate limit: 10/60s per org) |
| `GET` | `/api/app/voices` | List voice catalog entries |

#### `POST /api/app/agent-configs/{template_key}/test-call-token`
- **Request:**
```json
{
  "persona_prompt": "Optional unsaved override",
  "greeting_line": "Optional unsaved greeting",
  "language": "en"
}
```
- **Response (`200`):**
```json
{
  "token": "tct_...",
  "ws_path": "/api/voice/test-call?token=tct_...",
  "expires_in": 120
}
```
- **Errors:** `401` missing/invalid JWT, `404` template not found, `429` rate limit exceeded.

### Calls, Analytics & Billing
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/app/calls?limit=50` | List org calls (includes `is_test_call=true` browser demo calls) |
| `GET` | `/api/app/calls/{call_id}` | Call detail, `latency`, and `turnLatencies` (`404` if wrong org) |
| `GET` | `/api/app/calls/{call_id}/transcript` | Ordered `TranscriptEntry[]` |
| `GET` | `/api/app/calls/{call_id}/tool-calls` | Persisted `ToolCallEntry[]` |
| `GET` | `/api/app/analytics?days=30` | Counts, minutes, disposition/intent/health breakdowns, guardrail count |
| `GET` | `/api/app/billing/usage` | 30-day call count, minutes, plan quota |

### Compliance, Leads, KB, Workflows, Numbers & Integrations
| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/app/compliance/test-mode` | Enable 24h calling-window test mode for the org |
| `GET` | `/api/app/compliance/consent-summary` | List org consent records |
| `GET` / `POST` | `/api/app/leads` | List or upsert org leads (E.164 validated, regulated fields blocked) |
| `PATCH` | `/api/app/leads/{lead_id}` | Update lead name/status/fields |
| `POST` | `/api/app/leads/{lead_id}/call-now` | Run compliance gates and queue outbound call (`403` if blocked) |
| `GET` / `PUT` | `/api/app/leads/intake-schema` | Get or replace lead intake schema |
| `GET` / `POST` | `/api/app/leads/api-keys` | List or create lead ingest API keys (`wkl_...`) |
| `DELETE` | `/api/app/leads/api-keys/{key_id}` | Revoke lead API key (`204`) |
| `GET` / `POST` | `/api/app/knowledge-base` | List or ingest KB doc (multipart `text`, `url`, or `pdf`) |
| `DELETE` | `/api/app/knowledge-base/{doc_id}` | Delete KB doc and chunks (`204`) |
| `GET` | `/api/app/workflows` | List workflow templates merged with org custom graphs |
| `GET` | `/api/app/workflows/scaffold` | Return blank compliance-safe workflow scaffold |
| `PUT` | `/api/app/workflows/{template_key}` | Save validated org workflow graph |
| `POST` | `/api/app/workflows/ai-draft` | Draft workflow graph from description (deterministic in mock mode) |
| `POST` | `/api/app/workflows/preview` | Dry-run graph traversal with simulated split outcomes |
| `POST` | `/api/app/workflows/{template_key}/run` | Start a `WorkflowRun` |
| `GET` | `/api/app/workflow-runs` | List org workflow runs |
| `GET` | `/api/app/numbers` | List org phone numbers |
| `POST` | `/api/app/numbers/byo` | Register BYO E.164 phone number |
| `DELETE` | `/api/app/numbers/{number_id}` | Release phone number (`204`) |
| `GET` | `/api/app/integrations` | List org integrations (returns `configuredKeys`, never secrets) |
| `PUT` / `DELETE` | `/api/app/integrations/{provider}` | Upsert (encrypted at rest if key set) or delete integration |

---

## External Lead Ingest (`/api/leads/ingest`)
- `POST /api/leads/ingest` — `X-API-Key: wkl_...` (or Bearer). Validates E.164 phone and rejects regulated field keys (`422`). Returns `201 { "lead": { ... } }`.

## Voice Webhooks (`/api/voice/*`) — Telephony Placeholders (Milestone 2+)
- `POST /api/voice/incoming` — Twilio-format TwiML response pointing `<Stream>` at `/api/voice/stream/twilio`.
- `POST /api/voice/status-callback` — Idempotent call status update and workflow advancement.
- `POST /api/voice/calls/outbound` — Admin-authed outbound call placement behind compliance gates.

## Admin Ops (`/api/admin/*`) — `X-Admin-Key`
- `GET /api/admin/orgs`
- `GET` / `POST /api/admin/agent-templates`
- `GET` / `POST /api/admin/flags`, `DELETE /api/admin/flags/{flag_id}`
- `GET` / `POST /api/admin/dnc`, `DELETE /api/admin/dnc/{phone_number}`
- `GET /api/admin/compliance/overview`

