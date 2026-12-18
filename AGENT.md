# AGENT.md — Voice Agent Engine Reference

Technical guide to the `kora-py` real-time voice agent loop, prompt compiler, mock/live provider interfaces, tool registry, barge-in/turn-detection logic, and call state transitions.

---

## 1. Pipeline Topology (`packages/voice_engine/src/kora_voice_engine/pipeline.py`)

Each active WebSocket call runs inside one bounded Pipecat `PipelineWorker`:

```text
transport.input()
  → AudioDenoiseProcessor     (optional WindHighPassFilter + RollingNoiseFilter)
  → STTService                (MockSTTService in Milestone 1)
  → BargeInTurnProcessor      (persistence-gated barge-in + mid-thought hold buffer)
  → VoiceAgentProcessor       (greeting, LLM streaming, tool execution, control exit)
  → TTSService                (MockTTSService emitting 8 kHz PCM16 tone bursts)
  → transport.output()        (BrowserTestCallSerializer → base64 μ-law + JSON events)
```

---

## 2. Prompt Compiler (`prompts.py`)

All calls (browser Demo Call, text `test-chat`, `compiled-prompt` preview, and telephony) share one composition function: `compose_system_prompt(...)`.

Layers composed in order:
1. **Base persona prompt** — `{{agent_name}}` and `{{merchant_name}}` merge tags rendered via `render_merge_tags`; any unresolved `{{...}}` tags are stripped by `scrub_system_prompt`.
2. **Recording disclosure** (optional) — injected verbatim when supplied.
3. **Call-control & guardrail rules** (`build_call_control_block`):
   - Natural spoken output (no markdown/lists)
   - Topic boundary strictness (`low` / `medium` / `high`)
   - Prompt injection sensitivity (`low` / `medium` / `high`)
   - Optional abuse handling rule
   - Tone style (`friendly`, `formal`, `playful`, `empathetic`, `concise`)
   - Tool usage instructions dynamically matched to `tools_enabled` and `transfer_available`
4. **Caller memory block** (optional) — confirmed facts from previous calls with the same phone number.
5. **Known facts block** (optional) — confirmed and declined/unanswered fields already handled in this call.

Outbound spoken text is also scrubbed by `scrub_spoken_text` before TTS synthesis.

---

## 3. Provider Interfaces & Mocks (`packages/providers/`)

### LLM (`LlmClientProtocol`)
- **`MockLLMClient`** (`llm_litellm.py`) — Zero-cost deterministic streaming client:
  - Contains `"goodbye"` / `"bye"` / `"that's all"` → calls `setDisposition` + `hangUp` and says goodbye.
  - Contains `"transfer"` / `"human"` / `"agent"` → calls `setIntent` + `transferToHuman`.
  - Contains `"@"` → calls `captureField(field="email", value=last_token, heard=last_user)`.
  - Contains `"schedule"` / `"appointment"` / `"consult"` → calls `setIntent(intent="purchase_or_booking")`.
  - Otherwise echoes the utterance politely in two streamed `text_delta` chunks plus token usage metrics.
- **`LiteLLMClient`** (`llm_litellm.py`) — Streaming wrapper over `litellm.acompletion(..., stream=True)` with ordered `fallback_models` and streamed tool call assembly. Used when `MOCK_PROVIDERS=false`, or inside browser Demo Calls when `DEMO_LLM_USE_LIVE=true` and `GROQ_API_KEY` / `GEMINI_API_KEY` is configured.

### STT (`MockSTTService`, `stt/mock.py`)
- Computes RMS energy on incoming 8 kHz PCM16 frames.
- Emits `UserStartedSpeakingFrame` on speech onset, `InterimTranscriptionFrame` after `min_voiced_chunks` (default `2`), and finalized `TranscriptionFrame` + `UserStoppedSpeakingFrame` after `silence_chunks_to_finalize` (default `2`).
- Passes pre-finalized `TranscriptionFrame` directly downstream so simulated text-speech input works without audio hardware.

### TTS (`MockTTSService`, `tts/mock.py`)
- Generates deterministic 8 kHz PCM16 sine-wave tone bursts in 20 ms chunks (`TTSStartedFrame` → `TTSAudioRawFrame*` → `TTSStoppedFrame`).
- Sets `_interrupted = True` on `InterruptionFrame` and exits the synthesis loop immediately.

---

## 4. Tool Definitions (`tools/registry.py`)

`VoiceToolExecutor` validates arguments with Pydantic v2, enforces an 8-second timeout, records `ToolCallEntry` + `ToolCallLatency`, and logs guardrail events on policy violations:

| Tool | Purpose | Safety / Invariant |
| --- | --- | --- |
| `captureField` | Record durable caller fact (`field`, `value`, `heard`) | Blocks regulated keys (`ssn`, etc.); enforces `heard_in_caller_speech` provenance against `caller_tokens` |
| `markFieldUnanswered` | Record declined/evaded field (`value=None`) | Same regulated-key and provenance checks |
| `setIntent` | Classify caller intent | Auto-propagates opt-out (`cancellation_or_opt_out`) to DNC when `human_phone` is present |
| `setDisposition` | Record final call outcome & sentiment | Schedules callback on `callback-requested` when `human_phone` is present |
| `lookupInfo` | Query org knowledge base chunks | Uses `MockEmbeddingClient` in mock mode |
| `bookAppointment` | Book slot via calendar adapter | Outbound text guard checks `notes` |
| `crmSync` | Push summary + facts to CRM webhook | Outbound text guard; flags `UNDELIVERED_OUTCOME` on failure |
| `transferToHuman` | Request warm transfer | Disabled if no transfer target configured |
| `flagGuardrailEvent` | Agent self-reported safety event | Persisted in compliance repo |
| `sendSms` | Send follow-up SMS | Outbound text guard checks `body` |
| `sendDtmf` | Emit DTMF digits | Regex validated `^[0-9*#wW]{1,16}$` |
| `hangUp` | End call gracefully | Triggers `ended` WS event + `EndFrame` |

---

## 5. Barge-In & Turn Detection (`barge_in.py`, `turn_detection.py`)

- **While agent is speaking:**
  - `VADUserStartedSpeakingFrame`, `InterimTranscriptionFrame`, and `TranscriptionFrame` run through `decide_barge_in(...)` with streak persistence to reduce false interruptions from noise bursts.
  - Confirmed barge-in emits `InterruptionFrame` both **upstream** (transport/STT) and **downstream** (cancels active LLM `_turn_task`, aborts `MockTTSService`, and sends `{"type": "clear"}` to the browser).
- **Direct client interrupt:** Browser **Barge in** button sends `{"type": "barge_in"}` which `BrowserTestCallSerializer` turns directly into `InterruptionFrame`.
- **Mid-thought buffering:** Finalized `TranscriptionFrame` is checked by `CompositeTurnDetector(HeuristicTurnDetector())`. If the caller sounds mid-thought, `BargeInTurnProcessor` buffers for `mid_thought_hold_ms` (default `350` ms) before flushing the combined utterance to the agent.

---

## 6. Call State Transitions

```mermaid
stateDiagram-v2
    [*] --> connecting : POST test-call-token + WS open
    connecting --> listening : ready (greeting queued)
    listening --> speaking : TTS audio chunks
    speaking --> listening : TTSStopped / barge-in clear
    listening --> speaking : caller turn -> LLM -> TTS
    speaking --> ended : hangUp / transferToHuman
    listening --> ended : stop / WS close
    connecting --> error : invalid token / failure
    ended --> [*] : persist CallRecord + health
```

On exit (`finally` in `ws_test_call` and `ws_telephony_stream`), `classify_call_health(...)` marks the call `healthy`, `degraded`, or `silent-failure`, and writes `duration_seconds`, `ended_at`, `intent`, `disposition`, `sentiment`, `captured_state`, and `health_reasons`.

