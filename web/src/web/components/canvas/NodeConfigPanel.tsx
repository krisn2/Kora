import { Input } from "../ui/input";
import { Label } from "../ui/label";
import { Checkbox } from "../ui/checkbox";
import { NODE_STYLES } from "./node-styles";
import { WORKFLOW_OUTCOMES, MERGE_TAGS } from "./types";

function getMergeTags(vertical?: string): readonly string[] {
  return MERGE_TAGS[vertical || "agency"] || MERGE_TAGS.default;
}
import type { WorkflowNodeType } from "./types";

export type PersonaOption = { value: string; label: string };

type Props = {
  nodeType: WorkflowNodeType;
  config: Record<string, unknown>;
  onUpdate: (config: Record<string, unknown>) => void;
  /** Optional list of the org's agents to pick a call node's persona from.
   * When supplied (merchant canvas), the raw persona text input becomes a
   * dropdown so a merchant can't fat-finger a templateKey that doesn't map to
   * any real agent. Omitted in the admin template editor, which edits global
   * template keys by hand — there it falls back to the raw input. */
  personaOptions?: PersonaOption[];
};

export function NodeConfigPanel({ nodeType, config, onUpdate, personaOptions }: Props) {
  const style = NODE_STYLES[nodeType];

  function set(key: string, value: unknown) {
    onUpdate({ ...config, [key]: value });
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 pb-2 border-b border-border">
        <div className={`w-1 h-5 rounded-full ${style.color}`} />
        <h3 className="text-sm font-medium">{style.label}</h3>
      </div>

      {nodeType === "trigger" && <TriggerFields config={config} set={set} />}
      {nodeType === "wait" && <WaitFields config={config} set={set} />}
      {nodeType === "call" && <CallFields config={config} set={set} personaOptions={personaOptions} />}
      {nodeType === "conditionalSplit" && <SplitFields config={config} set={set} />}
      {nodeType === "sms" && <SmsFields config={config} set={set} />}
      {nodeType === "addToDnc" && <DncFields config={config} set={set} />}
      {nodeType === "webhook" && <WebhookFields config={config} set={set} />}
      {(nodeType === "dncCheck" || nodeType === "callingWindowCheck") && (
        <p className="text-xs text-muted-foreground">
          No configuration — this check runs automatically before any call or SMS reaches the
          customer, regardless of how the rest of the flow is wired.
        </p>
      )}
    </div>
  );
}

function TriggerFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  return (
    <div className="grid gap-1.5">
      <Label>Trigger Event</Label>
      <select
        value={(config.event as string) || "lead_submitted"}
        onChange={(e) => set("event", e.target.value)}
        className="rounded-md border border-border bg-background px-3 py-2 text-sm"
      >
        <option value="lead_submitted">Lead Submitted</option>
        <option value="inbound_missed_call">Inbound Missed Call</option>
        <option value="appointment_followup">Appointment Follow-up</option>
        <option value="manual_trigger">Manual Trigger</option>
      </select>
    </div>
  );
}

function WaitFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  return (
    <div className="grid gap-1.5">
      <Label>Delay (minutes)</Label>
      <Input
        type="number"
        min={1}
        value={Number(config.delayMinutes) || 60}
        max={10080}
        onChange={(e) => {
          const v = Number(e.target.value);
          set("delayMinutes", Math.max(1, Math.min(10080, Number.isFinite(v) ? v : 1)));
        }}
      />
      <p className="text-[10px] text-muted-foreground">
        = {((Number(config.delayMinutes) || 60) / 60).toFixed(1)} hours
      </p>
    </div>
  );
}

function CallFields({
  config,
  set,
  personaOptions,
}: {
  config: Record<string, unknown>;
  set: (k: string, v: unknown) => void;
  personaOptions?: PersonaOption[];
}) {
  const persona = (config.persona as string) || "";
  const hasUnlistedPersona =
    !!persona && !!personaOptions && !personaOptions.some((o) => o.value === persona);

  return (
    <div className="space-y-3">
      <div className="grid gap-1.5">
        <Label>Agent (persona)</Label>
        {personaOptions && personaOptions.length > 0 ? (
          <select
            value={persona}
            onChange={(e) => set("persona", e.target.value)}
            className="rounded-md border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="" disabled>
              Select an agent…
            </option>
            {personaOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
            {hasUnlistedPersona && (
              <option value={persona}>{persona} (custom)</option>
            )}
          </select>
        ) : (
          <Input
            value={persona}
            onChange={(e) => set("persona", e.target.value)}
            placeholder="agency-lead-qualifier"
          />
        )}
      </div>

      <div className="grid gap-1.5">
        <Label>Max duration (seconds)</Label>
        <Input
          type="number"
          min={30}
          value={Number(config.maxDurationSeconds) || ""}
          onChange={(e) => set("maxDurationSeconds", e.target.value ? Number(e.target.value) : undefined)}
          placeholder="Optional"
        />
      </div>
    </div>
  );
}

function SplitFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  const outcomes = (config.outcomes as string[]) || [];
  return (
    <div className="space-y-2">
      <Label>Active outcomes</Label>
      <div className="space-y-1.5 max-h-48 overflow-y-auto">
        {WORKFLOW_OUTCOMES.map((o) => (
          <label key={o} className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={outcomes.includes(o)}
              onCheckedChange={(checked) => {
                const next = checked
                  ? [...outcomes, o]
                  : outcomes.filter((x) => x !== o);
                set("outcomes", next);
              }}
            />
            {o}
          </label>
        ))}
      </div>
    </div>
  );
}

function SmsFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  return (
    <div className="space-y-3">
      <div className="grid gap-1.5">
        <Label>Template</Label>
        <textarea
          value={(config.template as string) || ""}
          onChange={(e) => set("template", e.target.value)}
          rows={4}
          className="rounded-md border border-border bg-background px-3 py-2 text-sm resize-y"
          placeholder="Hi {{caller_name}}, following up on your request..."
        />
      </div>
      <div>
        <p className="text-[10px] font-medium text-muted-foreground mb-1">Available merge tags:</p>
        <div className="flex flex-wrap gap-1">
          {getMergeTags().map((tag) => (
            <span key={tag} className="font-mono text-[10px] bg-muted px-1.5 py-0.5 rounded">
              {`{{${tag}}}`}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function DncFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  return (
    <div className="grid gap-1.5">
      <Label>Reason</Label>
      <Input
        value={(config.reason as string) || ""}
        onChange={(e) => set("reason", e.target.value)}
        placeholder="caller opted out"
      />
    </div>
  );
}

function WebhookFields({ config, set }: { config: Record<string, unknown>; set: (k: string, v: unknown) => void }) {
  const url = (config.url as string) || "";
  const isInvalid = url.length > 0 && !url.startsWith("https://") && !url.startsWith("http://");

  return (
    <div className="space-y-3">
      <div className="grid gap-1.5">
        <Label>URL</Label>
        <Input
          type="url"
          value={url}
          onChange={(e) => set("url", e.target.value)}
          placeholder="https://hooks.example.com/..."
          className={isInvalid ? "border-destructive" : ""}
        />
        {isInvalid && (
          <p className="text-[10px] text-destructive">URL must start with https:// or http://</p>
        )}
      </div>
    </div>
  );
}
