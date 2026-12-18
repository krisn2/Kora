# Wire Protocols — `kora-py`

This document defines the exact WebSocket protocol implemented for the Milestone 1 browser Demo Call (`/api/voice/test-call`) plus the interface contracts reserved for Milestone 2+ telephony streams and the webhook outbox.

---

## 1. Browser Demo Call WebSocket (`/api/voice/test-call`)

Implemented by `BrowserTestCallSerializer` (`packages/providers/src/kora_providers/telephony/serializers.py`) and `ws_test_call` (`apps/api/src/kora_api/routes/ws.py`).

### Two-Step Handshake & Auth
Because browser `WebSocket` APIs cannot send arbitrary `Authorization` headers:
1. Client sends authenticated `POST /api/app/agent-configs/{template_key}/test-call-token`.
2. Server mints a one-time token (`tct_<hex>`, TTL `120`s) stored in `storage.test_call_tokens`.
3. Client opens:
   ```text
   ws://localhost:5173/api/voice/test-call?token=tct_...
   ```
   (or `ws://127.0.0.1:8000/api/voice/test-call?token=tct_...` directly).
4. Server atomically calls `consume(token)`. Reusing or passing an expired token fails immediately before `accept()`.

### Close Codes
| Code | Reason | Meaning |
| --- | --- | --- |
| `1000` | Normal closure | Call ended cleanly (`hangUp`, `stop`, or client hangup) |
| `1013` | `Server is draining` | Instance is shutting down; retry on another replica |
| `4401` | `Invalid or expired token` | Missing, expired, or already-consumed `tct_*` token |

### Client → Server Frames (JSON text)
| `type` | Payload | Pipeline Frame | Behavior |
| --- | --- | --- | --- |
| `media` | `{ "type": "media", "audio": "<base64 mulaw 8kHz>" }` | `InputAudioRawFrame` (PCM16, 8 kHz, mono) | Decodes G.711 μ-law to PCM16 and pushes through denoise → `STTService` |
| `text` | `{ "type": "text", "text": "My email is alice@example.com" }` | `TranscriptionFrame` (`finalized=true`) | Simulated caller speech bypasses STT for deterministic/no-mic testing |
| `barge_in` / `interrupt` | `{ "type": "barge_in" }` | `InterruptionFrame` | Cancels active turn, stops `MockTTSService`, triggers `clear` back to client |
| `stop` | `{ "type": "stop" }` | `EndFrame` | Ends session cleanly and persists call record |

### Server → Client Frames (JSON text)
| `type` | Payload | Meaning |
| --- | --- | --- |
| `ready` | `{ "type": "ready", "call_id": "call_..." }` | Session accepted; `call_id` references the persisted `is_test_call=true` record |
| `audio` | `{ "type": "audio", "audio": "<base64 mulaw 8kHz>" }` | Outbound TTS chunk encoded as 8 kHz G.711 μ-law |
| `transcript` | `{ "type": "transcript", "role": "caller" \| "agent", "text": "..." }` | Finalized utterance for live transcript display |
| `tool_call` | `{ "type": "tool_call", "name": "captureField", "arguments": {...}, "result": {...} }` | Live notification emitted as each tool executes |
| `clear` | `{ "type": "clear" }` | Barge-in / interruption signal — client must immediately stop queued audio playback |
| `ended` | `{ "type": "ended", "reason": "caller said goodbye" }` | Agent invoked `hangUp` or `transferToHuman`; pipeline closes cleanly |
| `error` | `{ "type": "error", "message": "..." }` | Reserved for fatal pipeline errors |
| `failover` | `{ "type": "failover", "simulated": true, "channel": "stt" \| "tts", "from": "...", "to": "..." }` | Reserved for simulated/live provider failover notifications (Milestone 2+) |

### Audio Format Contract
- **Wire encoding:** Base64-encoded 8 kHz, mono G.711 μ-law (`audio/pcmu`).
- **Internal pipeline format:** 16-bit signed little-endian PCM (`<i2`), 8 kHz, mono.
- **Browser capture/playback:** `useVoiceTestCall` resamples between `AudioContext.sampleRate` (typically 48 kHz) and 8 kHz via `lib/audio-codec.ts`.

### Persistence on Close
Every `/api/voice/test-call` session creates a `CallRecord` with:
- `provider = "browser-sandbox"`
- `is_test_call = true`
- `from_number = "browser-demo"`
- `to_number = "<template_key>"`
- `TranscriptEntry` rows for greeting, caller turns, and agent replies
- `ToolCallEntry` and `ToolCallLatency` rows for every executed tool
- Final `duration_seconds`, `ended_at`, `intent`, `disposition`, `sentiment`, `captured_state`, `health_status`, and `health_reasons`.

---

## 2. Reserved Telephony Stream Protocol (`/api/voice/stream/{provider}`) — Milestone 2+

Scaffolding exists in `ws.py` and `serializers.py` using Pipecat's native frame serializers:
- `twilio` → `TwilioFrameSerializer` (`event: "connected"`, `"start"` with `streamSid` / `callSid` / `customParameters`, `"media"`, `"clear"`, `"stop"`)
- `plivo` → `PlivoFrameSerializer` (`streamId`, `callId`)
- `exotel` → `ExotelFrameSerializer` (`stream_sid`, `call_sid`, `mediaFormat.encoding`)

Signature verification (Twilio `X-Twilio-Signature`, Plivo/Exotel HMAC), live carrier adapters, and real PSTN callbacks are intentionally deferred to Milestone 2+.

---

## 3. Reserved Webhook Outbox Contract — Milestone 2+

`WebhookOutboxItem` schema (`packages/shared/src/kora_shared/models.py`):
```json
{
  "id": "wh_...",
  "org_id": "org_...",
  "event_type": "webhook.test | call.completed | lead.qualified",
  "payload": {},
  "target_url": "https://example.com/webhooks/kora",
  "status": "pending | delivered | dead-letter",
  "attempts": 0,
  "max_attempts": 5,
  "next_retry_at": "2026-12-18T16:00:00Z",
  "last_error": null,
  "delivered_at": null
}
```
Worker delivery uses exponential backoff and idempotency headers (planned for Milestone 2+).

