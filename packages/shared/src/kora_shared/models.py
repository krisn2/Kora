"""Pure Pydantic v2 domain models shared across storage, compliance, voice, workflows, and API."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from kora_shared.enums import (
    CallDirection,
    CallHealthStatus,
    ConsentChannel,
    ConsentPurpose,
    GuardrailCategory,
    GuardrailSource,
    LeadSource,
    LeadStatus,
    OrgStatus,
    StrictnessLevel,
    TelephonyProvider,
    ToneStyle,
    WorkflowRunStatus,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


# --- Auth & Tenancy ---


class User(BaseModel):
    id: str
    email: str
    full_name: str | None = None
    password_hash: str
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RefreshTokenRecord(BaseModel):
    id: str
    user_id: str
    token_hash: str
    expires_at: datetime
    revoked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Organization(BaseModel):
    id: str
    name: str | None = None
    vertical: str = "agency"
    plan_name: str | None = "starter"
    currency: str | None = "USD"
    country_code: str | None = "US"
    timezone: str | None = "America/New_York"
    contact_email: str | None = None
    outbound_number: str | None = None
    webhook_url: str | None = None
    telephony_provider: TelephonyProvider = TelephonyProvider.TWILIO
    twilio_mode: str = "platform"
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    plivo_auth_id: str | None = None
    plivo_auth_token: str | None = None
    exotel_sid: str | None = None
    exotel_api_key: str | None = None
    exotel_api_token: str | None = None
    exotel_subdomain: str | None = None
    human_transfer_number: str | None = None
    calling_window_test_mode_until: datetime | None = None
    status: OrgStatus = OrgStatus.ACTIVE
    last_activity_at: datetime = Field(default_factory=utc_now)
    created_at: datetime = Field(default_factory=utc_now)


class OrgMember(BaseModel):
    id: str
    user_id: str
    org_id: str
    role: str = "owner"
    email: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


# --- Agents & Numbers ---


class GuardrailSettings(BaseModel):
    topic_boundary_strictness: StrictnessLevel = StrictnessLevel.MEDIUM
    injection_sensitivity: StrictnessLevel = StrictnessLevel.MEDIUM
    abuse_handling_enabled: bool = True


class AgentTemplate(BaseModel):
    key: str
    vertical: str = "agency"
    name: str
    description: str | None = None
    default_persona_prompt: str | None = None
    literal_greeting_template: str | None = None
    default_tools: list[str] = Field(default_factory=list)
    active: bool = True
    visibility: Literal["public", "private"] = "public"
    owner_org_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class OrgAgentConfig(BaseModel):
    id: str
    org_id: str
    template_key: str
    persona_prompt: str | None = None
    enabled: bool = True
    name: str | None = None
    greeting_line: str | None = None
    closing_line: str | None = None
    tone_style: ToneStyle | None = None
    voice_provider: str | None = None
    voice_id: str | None = None
    voice_ids_by_provider: dict[str, str] | None = None
    language: str | None = None
    stt_provider: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    stt_fallback_order: list[str] | None = None
    tts_fallback_order: list[str] | None = None
    llm_fallback_models: list[str] | None = None
    tools_enabled: list[str] | None = None
    guardrails: GuardrailSettings | None = None
    first_call_delay_minutes: int | None = None
    retry_delay_minutes: int | None = None
    max_attempts: int | None = None
    phone_number_id: str | None = None
    human_transfer_number: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class OrgPhoneNumber(BaseModel):
    id: str
    org_id: str
    provider: TelephonyProvider
    phone_number: str
    status: Literal["active", "released"] = "active"
    number_series: Literal["140", "160", "1600"] | None = None
    source: Literal["purchased", "byo"] | None = None
    purchased_at: datetime = Field(default_factory=utc_now)


# --- Calls, Provenance & Telemetry ---


class CapturedField(BaseModel):
    """ADR-120 provenance-verified captured fact (value=None means asked & unanswered)."""

    value: str | None = None
    heard: str
    transcript_id: str | None = None
    turn: int


class CallRecord(BaseModel):
    id: str
    provider: TelephonyProvider | Literal["browser-sandbox"] = TelephonyProvider.TWILIO
    provider_call_sid: str
    org_id: str | None = None
    direction: CallDirection
    from_number: str
    to_number: str
    status: str = "in-progress"
    is_test_call: bool = False
    duration_seconds: int | None = None
    agent_persona: str | None = None
    recording_url: str | None = None
    webhook_url: str | None = None
    disposition: str | None = None
    sentiment: str | None = None
    intent: str | None = None
    stt_reconnect_count: int = 0
    provider_failover_count: int = 0
    captured_state: dict[str, CapturedField] = Field(default_factory=dict)
    disclosure_text: str | None = None
    disclosure_version: str | None = None
    disclosure_fired_at: datetime | None = None
    stt_provider_used: str | None = None
    tts_provider_used: str | None = None
    llm_provider_used: str | None = None
    estimated_cost_usd_cents: float | None = None
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: datetime | None = None
    lead_id: str | None = None
    health_status: CallHealthStatus | None = None
    health_reasons: list[str] | None = None


class CallLatency(BaseModel):
    call_id: str
    stt_connect_ms: int | None = None
    llm_ttft_ms: int | None = None
    tts_first_byte_ms: int | None = None
    pickup_to_first_audio_ms: int | None = None
    captured_at: datetime = Field(default_factory=utc_now)


class TurnLatency(BaseModel):
    id: str
    call_id: str
    turn_index: int
    llm_ttft_ms: int | None = None
    tts_first_byte_ms: int | None = None
    voice_to_voice_ms: int | None = None
    llm_provider_used: str | None = None
    endpoint_signal: Literal["speech_final", "utterance_end"] | None = None
    endpointing_delay_ms: int | None = None
    tts_socket_open_ms: int | None = None
    llm_input_tokens: int | None = None
    llm_cached_input_tokens: int | None = None
    llm_output_tokens: int | None = None
    captured_at: datetime = Field(default_factory=utc_now)


class TranscriptEntry(BaseModel):
    id: str
    call_id: str
    role: Literal["agent", "caller"]
    text: str
    sequence: int | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ToolCallEntry(BaseModel):
    id: str
    call_id: str
    tool_name: str
    input: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ToolCallLatency(BaseModel):
    id: str
    call_id: str
    tool_name: str
    tool_call_id: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
    success: bool | None = None
    timed_out: bool | None = None
    captured_at: datetime = Field(default_factory=utc_now)


class CallerMemoryRecord(BaseModel):
    org_id: str
    phone_number: str
    facts: dict[str, CapturedField] = Field(default_factory=dict)
    last_call_id: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)


# --- Compliance ---


class DoNotCallEntry(BaseModel):
    id: str
    phone_number: str
    reason: str | None = None
    source: str = "manual"
    added_at: datetime = Field(default_factory=utc_now)


class ConsentRecord(BaseModel):
    id: str
    org_id: str
    data_principal: str
    purpose: ConsentPurpose
    granted: bool = True
    granted_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime | None = None
    version: str
    channel: ConsentChannel
    source: str
    withdrawn_at: datetime | None = None


class OptOutEvent(BaseModel):
    id: str
    call_id: str
    org_id: str | None = None
    phone_number: str
    trigger_phrase: str | None = None
    fired_at: datetime = Field(default_factory=utc_now)
    dnc_propagated_at: datetime | None = None


class GuardrailEvent(BaseModel):
    id: str
    call_id: str
    org_id: str | None = None
    category: GuardrailCategory
    source: GuardrailSource
    detail: str | None = None
    fired_at: datetime = Field(default_factory=utc_now)


# --- Workflows & Scheduling ---


class WorkflowNode(BaseModel):
    id: str
    type: Literal[
        "trigger",
        "wait",
        "call",
        "conditionalSplit",
        "sms",
        "addToDnc",
        "webhook",
        "dncCheck",
        "callingWindowCheck",
    ]
    position: dict[str, float]
    config: dict[str, Any] = Field(default_factory=dict)
    locked: bool | None = None


class WorkflowEdge(BaseModel):
    id: str
    source: str
    target: str
    branch: str | None = None


class WorkflowGraph(BaseModel):
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)


class WorkflowTemplate(BaseModel):
    id: str
    vertical: str = "agency"
    name: str
    description: str = ""
    graph: WorkflowGraph
    active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class OrgWorkflowConfig(BaseModel):
    org_id: str
    template_key: str
    enabled: bool = True
    overrides: dict[str, dict[str, Any]] | None = None
    custom_graph: WorkflowGraph | None = None


class WorkflowRunNodeHistory(BaseModel):
    node_id: str
    entered_at: datetime


class WorkflowRun(BaseModel):
    id: str
    org_id: str | None = None
    template_key: str
    context: dict[str, str | int | float] = Field(default_factory=dict)
    current_node_id: str
    status: WorkflowRunStatus = WorkflowRunStatus.RUNNING
    version: int = 1
    node_history: list[WorkflowRunNodeHistory] = Field(default_factory=list)
    next_run_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ScheduledCall(BaseModel):
    id: str
    to_number: str
    workflow_name: str
    persona: str | None = None
    webhook_url: str | None = None
    attempt: int = 1
    max_attempts: int = 1
    run_at: datetime
    status: str = "pending"
    org_id: str | None = None
    metadata: dict[str, str | int | float] | None = None
    workflow_run_id: str | None = None
    last_block_reason: str | None = None
    last_block_detail: str | None = None
    blocked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class WebhookOutboxItem(BaseModel):
    id: str
    org_id: str | None = None
    event_type: str
    payload: dict[str, Any]
    target_url: str
    status: str = "pending"
    attempts: int = 0
    max_attempts: int = 5
    next_retry_at: datetime = Field(default_factory=utc_now)
    last_error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    delivered_at: datetime | None = None
    alerted_at: datetime | None = None


# --- Leads, KB, Integrations, Flags ---


class LeadFieldDef(BaseModel):
    key: str
    label: str
    type: Literal["text", "number", "enum", "boolean", "date"]
    required: bool = False
    options: list[str] | None = None
    pii_class: str | None = None


class Lead(BaseModel):
    id: str
    org_id: str
    phone: str
    name: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    status: LeadStatus = LeadStatus.NEW
    source: LeadSource = LeadSource.MANUAL
    first_seen_at: datetime = Field(default_factory=utc_now)
    last_activity_at: datetime = Field(default_factory=utc_now)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class LeadIntakeSchema(BaseModel):
    id: str
    org_id: str
    agent_id: str | None = None
    fields: list[LeadFieldDef] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class LeadApiKey(BaseModel):
    id: str
    org_id: str
    label: str
    key_hash: str
    created_at: datetime = Field(default_factory=utc_now)
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class KnowledgeDocument(BaseModel):
    id: str
    org_id: str
    title: str
    source_type: Literal["text", "url", "pdf"]
    source_url: str | None = None
    status: Literal["processing", "ready", "failed"] = "processing"
    error_message: str | None = None
    chunk_count: int = 0
    created_at: datetime = Field(default_factory=utc_now)


class KnowledgeChunk(BaseModel):
    id: str
    document_id: str
    org_id: str
    chunk_text: str
    embedding: list[float]
    created_at: datetime = Field(default_factory=utc_now)


class OrgIntegration(BaseModel):
    id: str
    org_id: str
    provider: str
    credentials: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class FeatureFlag(BaseModel):
    id: str
    key: str
    org_id: str = ""
    enabled: bool = False
    description: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class OnboardingState(BaseModel):
    org_id: str
    steps: dict[str, bool] = Field(default_factory=dict)
    dismissed: bool = False
    completed_at: datetime | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class AdminKey(BaseModel):
    id: str
    label: str
    key_hash: str
    created_at: datetime = Field(default_factory=utc_now)
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class AdminAuditLog(BaseModel):
    id: str
    actor: str
    action: str
    detail: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=utc_now)

