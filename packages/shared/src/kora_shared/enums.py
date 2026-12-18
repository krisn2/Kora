"""Shared domain enums and constants."""

from enum import StrEnum


class OrgStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class CallDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class CallHealthStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    SILENT_FAILURE = "silent-failure"


class TelephonyProvider(StrEnum):
    TWILIO = "twilio"
    PLIVO = "plivo"
    EXOTEL = "exotel"


class SttProvider(StrEnum):
    DEEPGRAM = "deepgram"
    SARVAM = "sarvam"
    ELEVENLABS = "elevenlabs"
    MOCK = "mock"


class TtsProvider(StrEnum):
    CARTESIA = "cartesia"
    ELEVENLABS = "elevenlabs"
    SARVAM = "sarvam"
    MOCK = "mock"


class ToneStyle(StrEnum):
    FRIENDLY = "friendly"
    FORMAL = "formal"
    PLAYFUL = "playful"
    EMPATHETIC = "empathetic"
    CONCISE = "concise"


class StrictnessLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ConsentPurpose(StrEnum):
    SERVICE = "service"
    TRANSACTIONAL = "transactional"
    MARKETING = "marketing"
    FEEDBACK = "feedback"


class ConsentChannel(StrEnum):
    IVR = "ivr"
    WEB = "web"
    IMPORT = "import"
    API = "api"


class LeadStatus(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    BOOKED = "booked"
    CLOSED = "closed"
    LOST = "lost"


class LeadSource(StrEnum):
    CALL = "call"
    FORM = "form"
    WEBHOOK = "webhook"
    CRM = "crm"
    MANUAL = "manual"


class WorkflowRunStatus(StrEnum):
    RUNNING = "running"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"


class GuardrailCategory(StrEnum):
    TOPIC_BOUNDARY = "topic-boundary"
    UNAUTHORIZED_PROMISE = "unauthorized-promise"
    PROMPT_INJECTION = "prompt-injection"
    ABUSE = "abuse"
    REGULATED_CAPTURE = "regulated-capture"
    FABRICATED_CAPTURE = "fabricated-capture"
    FABRICATED_OUTBOUND_TEXT = "fabricated-outbound-text"
    UNDELIVERED_OUTCOME = "undelivered-outcome"
    UNSOURCED_CLAIM = "unsourced-claim"
    UNKNOWN = "unknown"


class GuardrailSource(StrEnum):
    AGENT_SELF_REPORT = "agent-self-report"
    HEURISTIC_DETECTOR = "heuristic-detector"
    CAPTURE_GUARD = "capture-guard"
    OUTBOUND_TEXT_GUARD = "outbound-text-guard"
    CRM_SYNC = "crm-sync"
    SET_DISPOSITION_INVARIANT = "setDisposition-invariant"
    UNSOURCED_CLAIM_DETECTOR = "unsourced-claim-detector"


AVAILABLE_TOOL_NAMES: tuple[str, ...] = (
    "lookupInfo",
    "bookAppointment",
    "setDisposition",
    "setIntent",
    "crmSync",
    "captureField",
    "markFieldUnanswered",
    "hangUp",
    "transferToHuman",
    "flagGuardrailEvent",
    "sendSms",
    "sendDtmf",
)

WORKFLOW_OUTCOMES: tuple[str, ...] = (
    "answered",
    "no-answer",
    "busy",
    "failed",
    "voicemail",
    "interested",
    "not-interested",
    "callback-requested",
    "booked",
    "no-decision",
    "wrong-number",
    "default",
)

CALL_DISPOSITIONS: tuple[str, ...] = (
    "interested",
    "not-interested",
    "callback-requested",
    "booked",
    "no-decision",
    "wrong-number",
)

CALL_INTENTS: tuple[str, ...] = (
    "purchase_or_booking",
    "order_or_policy_inquiry",
    "complaint_or_dissatisfaction",
    "cancellation_or_opt_out",
    "escalation_request",
    "pricing_or_discount",
    "wrong_person_or_spam",
    "other",
)

SARVAM_PREFERRED_LANGUAGES: frozenset[str] = frozenset(
    {"hi", "hinglish", "mr", "ta", "te", "kn", "ml", "bn", "gu", "pa"}
)
