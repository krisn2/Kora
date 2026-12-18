import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRoute, Link } from "wouter";
import { Sparkles, Wrench, Copy, Check, ArrowLeft } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { EmptyState } from "../../components/shell/empty-state";
import { PageHeader } from "../../components/shell/page-header";
import { SkeletonCards } from "../../components/shell/skeletons";
import { TOOL_LABELS } from "../../lib/agent-config";
import { capturedValue, isUnanswered } from "../../lib/captured-state";

type CallDetail = {
  id: string;
  direction: string;
  from_number: string;
  to_number: string;
  status: string;
  is_test_call?: boolean;
  disposition: string | null;
  sentiment: string | null;
  intent: string | null;
  health_status: string | null;
  health_reasons: string[];
  estimated_cost_usd_cents: number | null;
  captured_state: Record<string, unknown>;
};

type TranscriptRow = { id: string; role: string; text: string; sequence: number };
type ToolCallRow = { id: string; tool_name: string; input: Record<string, unknown>; output?: Record<string, unknown> };

export function UserCallDetailPage() {
  const [, params] = useRoute<{ id: string }>(appPath("/calls/:id"));
  const id = params?.id ?? "";
  const [copied, setCopied] = useState(false);

  const detail = useQuery({
    queryKey: ["app-call", id],
    enabled: !!id,
    queryFn: async () => {
      const res = await appFetch(`/api/app/calls/${id}`);
      if (!res.ok) throw new Error(`call failed (${res.status})`);
      return (await res.json()) as { call: CallDetail };
    },
  });

  const transcript = useQuery({
    queryKey: ["app-call-transcript", id],
    enabled: !!id,
    queryFn: async () => {
      const res = await appFetch(`/api/app/calls/${id}/transcript`);
      if (!res.ok) throw new Error(`transcript failed (${res.status})`);
      return (await res.json()) as { transcript: TranscriptRow[] };
    },
  });

  const toolCalls = useQuery({
    queryKey: ["app-call-tools", id],
    enabled: !!id,
    queryFn: async () => {
      const res = await appFetch(`/api/app/calls/${id}/tool-calls`);
      if (!res.ok) throw new Error(`tools failed (${res.status})`);
      return (await res.json()) as { toolCalls: ToolCallRow[] };
    },
  });

  const c = detail.data?.call;

  function copyTranscript() {
    const text = (transcript.data?.transcript ?? []).map((t) => `${t.role}: ${t.text}`).join("\n");
    void navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="space-y-6 page-enter">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Link href={appPath("/calls")} className="inline-flex items-center gap-1 hover:text-foreground">
          <ArrowLeft className="size-3.5" /> Back to Calls
        </Link>
      </div>

      {detail.isLoading && <SkeletonCards count={2} lines={4} />}
      {detail.isError && <EmptyState title="Call not found" description="Could not load call details." />}

      {c && (
        <>
          <PageHeader
            title={`${c.direction === "inbound" ? c.from_number : c.to_number}`}
            description={`${c.is_test_call ? "Browser Demo Call · " : ""}Call ${c.id} · ${c.direction} · ${c.status}${c.disposition ? ` · ${c.disposition}` : ""}`}
          />

          <div className="grid gap-6 lg:grid-cols-3">
            <div className="lg:col-span-2 card-kora p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Transcript</h2>
                <button
                  type="button"
                  onClick={copyTranscript}
                  className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                >
                  {copied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
                  {copied ? "Copied" : "Copy"}
                </button>
              </div>
              {(transcript.data?.transcript ?? []).length === 0 ? (
                <p className="text-xs text-muted-foreground">No transcript lines recorded.</p>
              ) : (
                <div className="space-y-3">
                  {(transcript.data?.transcript ?? []).map((row) => (
                    <div
                      key={row.id}
                      className={`rounded-lg px-3.5 py-2.5 text-sm ${
                        row.role === "agent"
                          ? "bg-muted/50 border border-border"
                          : "bg-primary/10 border border-primary/20"
                      }`}
                    >
                      <div className="text-[11px] font-medium uppercase text-muted-foreground mb-0.5">
                        {row.role}
                      </div>
                      <div>{row.text}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-6">
              <div className="card-kora p-5 space-y-3">
                <h2 className="text-sm font-semibold flex items-center gap-1.5">
                  <Sparkles className="size-4 text-primary" /> Captured Facts
                </h2>
                {Object.keys(c.captured_state ?? {}).length === 0 ? (
                  <p className="text-xs text-muted-foreground">No structured fields captured.</p>
                ) : (
                  <dl className="space-y-2 text-xs">
                    {Object.entries(c.captured_state ?? {}).map(([k, v]) => (
                      <div key={k} className="border-b border-border/50 pb-1.5">
                        <dt className="font-mono text-muted-foreground">{k}</dt>
                        <dd className="font-medium mt-0.5">
                          {isUnanswered(v) ? (
                            <span className="italic text-muted-foreground">Unanswered</span>
                          ) : (
                            capturedValue(v)
                          )}
                        </dd>
                      </div>
                    ))}
                  </dl>
                )}
              </div>

              <div className="card-kora p-5 space-y-3">
                <h2 className="text-sm font-semibold flex items-center gap-1.5">
                  <Wrench className="size-4 text-muted-foreground" /> Tool Calls
                </h2>
                {(toolCalls.data?.toolCalls ?? []).length === 0 ? (
                  <p className="text-xs text-muted-foreground">No tools called on this call.</p>
                ) : (
                  <ul className="space-y-2 text-xs">
                    {(toolCalls.data?.toolCalls ?? []).map((tc) => (
                      <li key={tc.id} className="rounded border border-border p-2 space-y-1">
                        <div className="font-medium">
                          {TOOL_LABELS[tc.tool_name as keyof typeof TOOL_LABELS] ?? tc.tool_name}
                        </div>
                        <pre className="overflow-x-auto text-[10px] text-muted-foreground">
                          {JSON.stringify(tc.input)}
                        </pre>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

