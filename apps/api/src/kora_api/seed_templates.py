"""Seed generic company/agency agent templates and default workflow templates."""

from kora_shared.config import Settings
from kora_shared.enums import ToneStyle
from kora_shared.models import (
    AgentTemplate,
    OrgAgentConfig,
    Organization,
    OrgMember,
    User,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowTemplate,
)
from kora_storage.protocols import StorageBundle

from kora_api.auth.security import hash_password

DEMO_USER_ID = "usr_demo_agency"
DEMO_ORG_ID = "org_demo_agency"
DEMO_MEMBER_ID = "mem_demo_agency"
DEMO_AGENT_CONFIG_ID = "ac_demo_receptionist"

AGENCY_AGENT_TEMPLATES: tuple[AgentTemplate, ...] = (
    AgentTemplate(
        key="agency-inbound-receptionist",
        vertical="agency",
        name="Inbound Receptionist",
        description=(
            "Answers incoming business calls, answers FAQs from your knowledge base, "
            "captures caller contact details, and routes urgent inquiries to a team member."
        ),
        default_persona_prompt=(
            "You are the front-desk receptionist for {{merchant_name}}. Greet the caller warmly, "
            "identify what they need in the first exchange, answer factual questions strictly "
            "from the knowledge base using lookupInfo, capture their name and email/callback "
            "preference, and transfer to a human only when requested or when specialist help "
            "is needed."
        ),
        literal_greeting_template=(
            "Hi, thanks for calling {{merchant_name}}! This is {{agent_name}} — "
            "how can I help you today?"
        ),
        default_tools=[
            "lookupInfo",
            "captureField",
            "markFieldUnanswered",
            "setIntent",
            "setDisposition",
            "transferToHuman",
            "bookAppointment",
            "flagGuardrailEvent",
            "hangUp",
        ],
    ),
    AgentTemplate(
        key="agency-lead-qualifier",
        vertical="agency",
        name="Lead Qualifier & Callback",
        description=(
            "Follows up with inbound leads, qualifies scope/budget/timeline without fabricating "
            "facts, and schedules a callback or warm transfer."
        ),
        default_persona_prompt=(
            "You are a qualification specialist calling on behalf of {{merchant_name}}. Confirm "
            "you are speaking with the right person, ask one concise question at a time to "
            "understand their goal, timeline, and preferred next step, record verified answers "
            "with captureField, and schedule a follow-up or transfer when qualified."
        ),
        literal_greeting_template=(
            "Hi, this is {{agent_name}} calling from {{merchant_name}} to follow up on your "
            "inquiry. Do you have two quick minutes?"
        ),
        default_tools=[
            "lookupInfo",
            "captureField",
            "markFieldUnanswered",
            "bookAppointment",
            "setIntent",
            "setDisposition",
            "transferToHuman",
            "crmSync",
            "flagGuardrailEvent",
            "hangUp",
        ],
    ),
    AgentTemplate(
        key="agency-appointment-setter",
        vertical="agency",
        name="Appointment Setter",
        description=(
            "Confirms availability, books calendar appointments, sends optional confirmation SMS, "
            "or live-transfers warm prospects."
        ),
        default_persona_prompt=(
            "You are an appointment coordinator for {{merchant_name}}. Confirm the caller's "
            "interest, agree on a clear date and time, book the slot via bookAppointment, and "
            "wrap up politely."
        ),
        literal_greeting_template=(
            "Hi, this is {{agent_name}} with {{merchant_name}} calling to help get your session "
            "scheduled. Is now a good time?"
        ),
        default_tools=[
            "captureField",
            "markFieldUnanswered",
            "bookAppointment",
            "transferToHuman",
            "sendSms",
            "setIntent",
            "setDisposition",
            "crmSync",
            "flagGuardrailEvent",
            "hangUp",
        ],
    ),
    AgentTemplate(
        key="agency-feedback-nps",
        vertical="agency",
        name="Post-Call Feedback / NPS",
        description=(
            "Collects a 1-5 satisfaction score and brief comment after a service interaction, "
            "escalating unhappy callers promptly."
        ),
        default_persona_prompt=(
            "You are following up on behalf of {{merchant_name}} to gather brief feedback. Ask "
            "for a 1-to-5 rating and one short comment, record them with captureField, and if "
            "the caller is dissatisfied offer a human follow-up."
        ),
        literal_greeting_template=(
            "Hi, this is {{agent_name}} from {{merchant_name}} checking in for a quick 1-minute "
            "feedback question — is now okay?"
        ),
        default_tools=[
            "captureField",
            "markFieldUnanswered",
            "setIntent",
            "setDisposition",
            "transferToHuman",
            "crmSync",
            "flagGuardrailEvent",
            "hangUp",
        ],
    ),
)

AGENCY_WORKFLOW_TEMPLATES: tuple[WorkflowTemplate, ...] = (
    WorkflowTemplate(
        id="agency-lead-followup-v1",
        vertical="agency",
        name="Lead Follow-Up Sequence",
        description=(
            "Calls new leads after DNC & calling-window checks, retries unanswered attempts, "
            "and dispatches webhooks on qualified outcomes."
        ),
        graph=WorkflowGraph(
            nodes=[
                WorkflowNode(
                    id="trigger-1",
                    type="trigger",
                    position={"x": 300, "y": 0},
                    config={"event": "lead_created"},
                ),
                WorkflowNode(
                    id="dnc-1",
                    type="dncCheck",
                    position={"x": 300, "y": 100},
                    config={},
                    locked=True,
                ),
                WorkflowNode(
                    id="window-1",
                    type="callingWindowCheck",
                    position={"x": 300, "y": 200},
                    config={},
                    locked=True,
                ),
                WorkflowNode(
                    id="call-1",
                    type="call",
                    position={"x": 300, "y": 320},
                    config={"persona": "agency-lead-qualifier"},
                ),
                WorkflowNode(
                    id="split-1",
                    type="conditionalSplit",
                    position={"x": 300, "y": 440},
                    config={
                        "outcomes": ["interested", "booked", "no-answer", "busy", "not-interested"]
                    },
                ),
                WorkflowNode(
                    id="wait-retry",
                    type="wait",
                    position={"x": 550, "y": 560},
                    config={"delayMinutes": 60},
                ),
                WorkflowNode(
                    id="call-2",
                    type="call",
                    position={"x": 550, "y": 680},
                    config={"persona": "agency-lead-qualifier"},
                ),
                WorkflowNode(
                    id="webhook-qualified",
                    type="webhook",
                    position={"x": 80, "y": 560},
                    config={
                        "url": "",
                        "payloadTemplate": {
                            "workflow_action": "lead_qualified",
                            "to_number": "{{to_number}}",
                        },
                    },
                ),
                WorkflowNode(
                    id="dnc-declined",
                    type="addToDnc",
                    position={"x": 320, "y": 580},
                    config={"reason": "caller declined follow-up"},
                ),
            ],
            edges=[
                WorkflowEdge(id="e1", source="trigger-1", target="dnc-1"),
                WorkflowEdge(id="e2", source="dnc-1", target="window-1"),
                WorkflowEdge(id="e3", source="window-1", target="call-1"),
                WorkflowEdge(id="e4", source="call-1", target="split-1"),
                WorkflowEdge(
                    id="e5", source="split-1", target="webhook-qualified", branch="interested"
                ),
                WorkflowEdge(
                    id="e6", source="split-1", target="webhook-qualified", branch="booked"
                ),
                WorkflowEdge(id="e7", source="split-1", target="wait-retry", branch="no-answer"),
                WorkflowEdge(id="e8", source="split-1", target="wait-retry", branch="busy"),
                WorkflowEdge(
                    id="e9", source="split-1", target="dnc-declined", branch="not-interested"
                ),
                WorkflowEdge(id="e10", source="wait-retry", target="call-2"),
            ],
        ),
    ),
)


async def seed_defaults(storage: StorageBundle, settings: Settings | None = None) -> None:
    """Idempotently seed generic company/agency templates and default demo workspace."""
    for tpl in AGENCY_AGENT_TEMPLATES:
        await storage.agents.upsert_template(tpl)
    for wf in AGENCY_WORKFLOW_TEMPLATES:
        await storage.workflows.upsert_template(wf)

    if settings is not None and not settings.seed_demo_user:
        return

    email = (settings.demo_user_email if settings else "demo@kora.local").strip().lower()
    password = settings.demo_user_password if settings else "DemoPass123!"
    org_name = (settings.demo_org_name if settings else "Demo Agency").strip()

    user = await storage.users.get_by_email(email)
    if user is None:
        user = await storage.users.create_user(
            User(
                id=DEMO_USER_ID,
                email=email,
                full_name="Demo User",
                password_hash=hash_password(password),
            )
        )

    member = await storage.orgs.get_member_by_user(user.id)
    if member is None:
        org = Organization(
            id=DEMO_ORG_ID,
            name=org_name,
            vertical="agency",
            contact_email=email,
        )
        member = OrgMember(
            id=DEMO_MEMBER_ID,
            user_id=user.id,
            org_id=org.id,
            role="owner",
            email=email,
        )
        org, member = await storage.orgs.create_org_with_owner(org, member)
        org_id = org.id
    else:
        org_id = member.org_id

    existing_cfg = await storage.agents.get_org_config(org_id, "agency-inbound-receptionist")
    if existing_cfg is None:
        tpl = AGENCY_AGENT_TEMPLATES[0]
        await storage.agents.upsert_org_config(
            OrgAgentConfig(
                id=DEMO_AGENT_CONFIG_ID,
                org_id=org_id,
                template_key=tpl.key,
                name="Inbound Receptionist",
                persona_prompt=tpl.default_persona_prompt,
                greeting_line=tpl.literal_greeting_template,
                tone_style=ToneStyle.FRIENDLY,
                tools_enabled=list(tpl.default_tools),
                enabled=True,
                language="en",
            )
        )

