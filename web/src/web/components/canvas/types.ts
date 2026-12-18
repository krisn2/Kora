export type WorkflowNodeType =
  | "trigger"
  | "wait"
  | "call"
  | "conditionalSplit"
  | "sms"
  | "addToDnc"
  | "webhook"
  | "dncCheck"
  | "callingWindowCheck";

export type TriggerConfig = {
  event: "inbound_missed_call" | "lead_submitted" | "appointment_followup" | "manual_trigger";
};

export type WaitConfig = {
  delayMinutes: number;
};

export type CallConfig = {
  persona: string;
  maxDurationSeconds?: number;
};

export type ConditionalSplitConfig = {
  outcomes: string[];
};

export type SmsConfig = {
  template: string;
};

export type AddToDncConfig = {
  reason: string;
};

export type WebhookConfig = {
  url: string;
  payloadTemplate?: Record<string, string>;
};

export type ComplianceCheckConfig = Record<string, never>;

export type NodeConfig =
  | TriggerConfig
  | WaitConfig
  | CallConfig
  | ConditionalSplitConfig
  | SmsConfig
  | AddToDncConfig
  | WebhookConfig
  | ComplianceCheckConfig;

export type WorkflowNode = {
  id: string;
  type: WorkflowNodeType;
  position: { x: number; y: number };
  config: NodeConfig;
  locked?: boolean;
};

export type WorkflowEdge = {
  id: string;
  source: string;
  target: string;
  branch?: string | null;
};

export type WorkflowGraph = {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
};

export const WORKFLOW_OUTCOMES = [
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
] as const;

export const MERGE_TAGS: Record<string, readonly string[]> = {
  agency: [
    "caller_name",
    "company_name",
    "agent_name",
    "callback_time",
    "attempt_number",
    "to_number",
  ],
  default: ["caller_name", "company_name", "agent_name", "attempt_number", "to_number"],
} as const;
