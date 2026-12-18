import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useRoute } from "wouter";
import { Bot, Loader as Loader2, Mic, Shield, User, Save, ArrowLeft } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { useUnsavedChanges } from "../../hooks/useUnsavedChanges";
import { useUser } from "../../components/app/user-shell";
import { PageHeader } from "../../components/shell/page-header";
import { SkeletonCards } from "../../components/shell/skeletons";
import { Button } from "../../components/ui/button";
import { Switch } from "../../components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { PreviewButton } from "../../components/agent-preview/PreviewButton";
import { PreviewDrawer } from "../../components/agent-preview/PreviewDrawer";
import { VoicePicker } from "../../components/voice/VoicePicker";
import {
  AVAILABLE_TOOL_NAMES,
  RECOMMENDED_LANGUAGES,
  RECOMMENDED_LLM_MODELS,
  STRICTNESS_LEVELS,
  STT_COST_TIERS,
  STT_PROVIDER_LABELS,
  STT_PROVIDERS,
  TONE_STYLES,
  TOOL_EDITOR_META,
  TOOL_GROUPS,
  TTS_COST_TIERS,
  TTS_PROVIDER_LABELS,
  TTS_PROVIDERS,
  type AgentConfigRow,
  type FormState,
  fieldCls,
  formToPayload,
  labelCls,
  toFormState,
} from "../../lib/agent-config";

function AgentDetailEditor({ row }: { row: AgentConfigRow }) {
  const { me } = useUser();
  const queryClient = useQueryClient();
  const [, setLocation] = useLocation();
  const [form, setForm] = useState<FormState>(() => toFormState(row));
  const [dirty, setDirty] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);

  useEffect(() => {
    setForm(toFormState(row));
    setDirty(false);
  }, [row.templateKey]);

  useUnsavedChanges(dirty);

  const save = useMutation({
    mutationFn: async () => {
      const res = await appFetch(`/api/app/agent-configs/${encodeURIComponent(row.templateKey)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(formToPayload(form)),
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Save failed (${res.status})`);
      return data;
    },
    onSuccess: () => {
      toast.success("Agent configuration saved");
      setDirty(false);
      void queryClient.invalidateQueries({ queryKey: ["app-agent-configs"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Save failed"),
  });

  function patch(partial: Partial<FormState>) {
    setForm((prev) => ({ ...prev, ...partial }));
    setDirty(true);
  }

  function toggleTool(tool: string) {
    if (tool === "hangUp") return;
    const exists = form.toolsEnabled.includes(tool);
    patch({
      toolsEnabled: exists ? form.toolsEnabled.filter((t) => t !== tool) : [...form.toolsEnabled, tool],
    });
  }

  const effectiveTransfer = form.humanTransferNumber.trim() || me.org.human_transfer_number;

  return (
    <div className="space-y-6 page-enter">
      <div className="flex items-center justify-between gap-4">
        <button
          type="button"
          onClick={() => setLocation(appPath("/agents"))}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-3.5" /> All Agents
        </button>
        <div className="flex items-center gap-2">
          <PreviewButton onClick={() => setPreviewOpen(true)} />
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? <Loader2 className="size-4 animate-spin mr-1.5" /> : <Save className="size-4 mr-1.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <PageHeader
        title={form.name || row.templateName}
        description={row.description ?? `Template key: ${row.templateKey}`}
        actions={
          <label className="flex items-center gap-2 text-sm">
            <Switch checked={form.enabled} onCheckedChange={(v) => patch({ enabled: v })} />
            <span>{form.enabled ? "Enabled" : "Paused"}</span>
          </label>
        }
      />

      <Tabs defaultValue="persona" className="space-y-4">
        <TabsList>
          <TabsTrigger value="persona" className="gap-1.5">
            <User className="size-3.5" /> Persona &amp; Prompt
          </TabsTrigger>
          <TabsTrigger value="voice" className="gap-1.5">
            <Mic className="size-3.5" /> Voice &amp; Model
          </TabsTrigger>
          <TabsTrigger value="guardrails" className="gap-1.5">
            <Shield className="size-3.5" /> Tools &amp; Guardrails
          </TabsTrigger>
        </TabsList>

        <TabsContent value="persona" className="card-kora p-6 space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className={labelCls}>Agent Name</label>
              <input className={fieldCls} value={form.name} onChange={(e) => patch({ name: e.target.value })} />
            </div>
            <div>
              <label className={labelCls}>Tone Style</label>
              <select className={fieldCls} value={form.toneStyle} onChange={(e) => patch({ toneStyle: e.target.value })}>
                {TONE_STYLES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className={labelCls}>Opening Greeting</label>
            <input
              className={fieldCls}
              value={form.greetingLine}
              onChange={(e) => patch({ greetingLine: e.target.value })}
              placeholder="Hi, this is {{agent_name}} from {{merchant_name}}. How can I help today?"
            />
          </div>

          <div>
            <label className={labelCls}>System Persona Prompt</label>
            <textarea
              rows={8}
              className={fieldCls}
              value={form.personaPrompt}
              onChange={(e) => patch({ personaPrompt: e.target.value })}
            />
          </div>

          <div>
            <label className={labelCls}>Human Transfer Number Override (optional E.164)</label>
            <input
              className={fieldCls}
              value={form.humanTransferNumber}
              onChange={(e) => patch({ humanTransferNumber: e.target.value })}
              placeholder={me.org.human_transfer_number ?? "+14155550123"}
            />
            {!effectiveTransfer && (
              <p className="mt-1 text-xs text-amber-600">
                No agent or workspace transfer number configured; transferToHuman will be disabled on calls.
              </p>
            )}
          </div>
        </TabsContent>

        <TabsContent value="voice" className="card-kora p-6 space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className={labelCls}>STT Provider</label>
              <select
                className={fieldCls}
                value={form.sttProvider}
                onChange={(e) => patch({ sttProvider: e.target.value })}
              >
                {STT_PROVIDERS.map((p) => (
                  <option key={p} value={p}>
                    {STT_PROVIDER_LABELS[p]} ({STT_COST_TIERS[p]?.tier})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className={labelCls}>TTS Provider</label>
              <select
                className={fieldCls}
                value={form.voiceProvider}
                onChange={(e) => patch({ voiceProvider: e.target.value })}
              >
                {TTS_PROVIDERS.map((p) => (
                  <option key={p} value={p}>
                    {TTS_PROVIDER_LABELS[p]} ({TTS_COST_TIERS[p]?.tier})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className={labelCls}>Voice</label>
              <VoicePicker
                provider={form.voiceProvider}
                value={form.voiceId}
                onChange={(voiceId) => patch({ voiceId })}
              />
            </div>

            <div>
              <label className={labelCls}>Language</label>
              <select className={fieldCls} value={form.language} onChange={(e) => patch({ language: e.target.value })}>
                {RECOMMENDED_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className={labelCls}>LLM Model (LiteLLM ID)</label>
            <input
              list="recommended-llms"
              className={fieldCls}
              value={form.llmModel}
              onChange={(e) => patch({ llmModel: e.target.value })}
            />
            <datalist id="recommended-llms">
              {RECOMMENDED_LLM_MODELS.map((m) => (
                <option key={m.model} value={m.model}>
                  {m.label}
                </option>
              ))}
            </datalist>
          </div>
        </TabsContent>

        <TabsContent value="guardrails" className="card-kora p-6 space-y-6">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className={labelCls}>Topic Boundary Strictness</label>
              <select
                className={fieldCls}
                value={form.topicBoundaryStrictness}
                onChange={(e) => patch({ topicBoundaryStrictness: e.target.value })}
              >
                {STRICTNESS_LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className={labelCls}>Prompt Injection Sensitivity</label>
              <select
                className={fieldCls}
                value={form.injectionSensitivity}
                onChange={(e) => patch({ injectionSensitivity: e.target.value })}
              >
                {STRICTNESS_LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {l}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-4">
            {TOOL_GROUPS.map((group) => {
              const tools = AVAILABLE_TOOL_NAMES.filter((name) => TOOL_EDITOR_META[name].group === group.key);
              return (
                <div key={group.key} className="space-y-2">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      {group.label}
                    </h3>
                    <p className="text-xs text-muted-foreground">{group.hint}</p>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {tools.map((name) => {
                      const meta = TOOL_EDITOR_META[name];
                      const checked = form.toolsEnabled.includes(name);
                      return (
                        <label
                          key={name}
                          className="flex items-start gap-2.5 rounded-lg border border-border p-3 text-xs cursor-pointer hover:bg-muted/30"
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={name === "hangUp"}
                            onChange={() => toggleTool(name)}
                            className="mt-0.5"
                          />
                          <div>
                            <div className="font-medium">{meta.label}</div>
                            <div className="text-muted-foreground">{meta.description}</div>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </TabsContent>
      </Tabs>

      <PreviewDrawer
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        templateName={form.name || row.templateName}
        chatFetchFn={(messages) =>
          appFetch(`/api/app/agent-configs/${encodeURIComponent(row.templateKey)}/test-chat`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ messages, persona_prompt: form.personaPrompt }),
          })
        }
        testCallTokenFetchFn={() =>
          appFetch(`/api/app/agent-configs/${encodeURIComponent(row.templateKey)}/test-call-token`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              persona_prompt: form.personaPrompt,
              greeting_line: form.greetingLine,
              language: form.language,
            }),
          })
        }
        compiledPromptFetchFn={() =>
          appFetch(`/api/app/agent-configs/${encodeURIComponent(row.templateKey)}/compiled-prompt`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              persona_prompt: form.personaPrompt,
              tone_style: form.toneStyle,
              language: form.language,
              tools_enabled: form.toolsEnabled,
              guardrails: {
                topic_boundary_strictness: form.topicBoundaryStrictness,
                injection_sensitivity: form.injectionSensitivity,
                abuse_handling_enabled: form.abuseHandlingEnabled,
              },
            }),
          })
        }
        configKey={JSON.stringify(form)}
      />
    </div>
  );
}

export function UserAgentsPage() {
  const [, params] = useRoute<{ agentKey: string }>(appPath("/agents/:agentKey"));
  const [, setLocation] = useLocation();
  const agentKey = params?.agentKey;

  const configs = useQuery({
    queryKey: ["app-agent-configs"],
    queryFn: async () => {
      const res = await appFetch("/api/app/agent-configs");
      if (!res.ok) throw new Error(`agents failed (${res.status})`);
      return (await res.json()) as { agentConfigs: AgentConfigRow[] };
    },
  });

  if (configs.isLoading) {
    return <SkeletonCards count={4} lines={3} />;
  }

  const rows = configs.data?.agentConfigs ?? [];
  if (agentKey) {
    const selected = rows.find((r) => r.templateKey === agentKey);
    if (selected) {
      return <AgentDetailEditor row={selected} />;
    }
  }

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Voice Agents"
        description="Configure persona prompts, tools, voice synthesis, and test calls for your workspace agents."
      />

      <div className="grid gap-5 md:grid-cols-2">
        {rows.map((row) => {
          const enabled = row.config?.enabled ?? false;
          return (
            <div
              key={row.templateKey}
              onClick={() => setLocation(appPath(`/agents/${row.templateKey}`))}
              className="card-kora card-lift p-5 cursor-pointer space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
                    <Bot className="size-4" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold">{row.config?.name ?? row.templateName}</h2>
                    <div className="font-mono text-[11px] text-muted-foreground">{row.templateKey}</div>
                  </div>
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    enabled ? "bg-success-soft text-success" : "bg-muted text-muted-foreground"
                  }`}
                >
                  {enabled ? "Live" : "Unconfigured"}
                </span>
              </div>
              <p className="text-xs text-muted-foreground leading-relaxed">{row.description}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}

