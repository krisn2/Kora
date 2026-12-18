import { useCallback, useMemo, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { X, Play, Phone, PhoneOff, Loader as Loader2, ShieldCheck, Clock, MessageSquare, Webhook, Ban, GitBranch, Flag } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { useVoiceTestCall } from "../../hooks/useVoiceTestCall";
import { Button } from "../ui/button";
import type { WorkflowGraph } from "../canvas/types";

type PreviewStep = {
  nodeId: string;
  nodeType: string;
  branchTaken: string | null;
};

const TYPE_ICON: Record<string, typeof Play> = {
  trigger: Flag,
  dncCheck: ShieldCheck,
  callingWindowCheck: ShieldCheck,
  wait: Clock,
  call: Phone,
  conditionalSplit: GitBranch,
  sms: MessageSquare,
  addToDnc: Ban,
  webhook: Webhook,
};

export function FlowPreviewPanel({
  templateKey,
  graph,
  onClose,
}: {
  templateKey: string;
  graph: WorkflowGraph;
  onClose: () => void;
}) {
  const splits = useMemo(() => {
    return graph.nodes
      .filter((n) => n.type === "conditionalSplit")
      .map((n) => {
        const branches = graph.edges
          .filter((e) => e.source === n.id && e.branch)
          .map((e) => e.branch as string);
        return { id: n.id, branches };
      })
      .filter((s) => s.branches.length > 0);
  }, [graph]);

  const [selections, setSelections] = useState<Record<string, string>>(() =>
    Object.fromEntries(splits.map((s) => [s.id, s.branches[0]])),
  );
  const [steps, setSteps] = useState<PreviewStep[] | null>(null);

  const run = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/workflows/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ graph, outcomes_by_split: selections }),
      });
      if (!res.ok) {
        const err = (await res.json().catch(() => ({}))) as { detail?: string; error?: string };
        throw new Error(err.detail || err.error || `Preview failed (${res.status})`);
      }
      return (await res.json()) as { steps: PreviewStep[] };
    },
    onSuccess: (data) => setSteps(data.steps),
  });

  const firstCallPersona = useMemo(() => {
    const callNode = graph.nodes.find((n) => n.type === "call");
    return (callNode?.config as { persona?: string } | undefined)?.persona || "agency-lead-qualifier";
  }, [graph]);

  const tokenFetch = useCallback(
    () =>
      appFetch(`/api/app/agent-configs/${encodeURIComponent(firstCallPersona)}/test-call-token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      }),
    [firstCallPersona],
  );
  const call = useVoiceTestCall(tokenFetch);

  return (
    <div className="w-[340px] border-l border-border bg-card flex flex-col h-full">
      <div className="flex items-center justify-between px-4 py-3 border-b border-border">
        <div>
          <h3 className="text-sm font-semibold">Dry-Run Flow ({templateKey})</h3>
          <p className="text-[11px] text-muted-foreground">Walk branches & test the linked voice agent.</p>
        </div>
        <button type="button" onClick={onClose} className="text-muted-foreground hover:text-foreground">
          <X className="size-4" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {splits.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">Outcome branches to simulate</p>
            {splits.map((s) => (
              <div key={s.id} className="flex items-center justify-between gap-2 text-xs">
                <span className="truncate font-mono text-muted-foreground">{s.id}</span>
                <select
                  value={selections[s.id] ?? s.branches[0]}
                  onChange={(e) => setSelections((prev) => ({ ...prev, [s.id]: e.target.value }))}
                  className="rounded border border-border bg-background px-2 py-1 text-xs"
                >
                  {s.branches.map((b) => (
                    <option key={b} value={b}>
                      {b}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
        )}

        <Button size="sm" onClick={() => run.mutate()} disabled={run.isPending} className="w-full">
          {run.isPending ? <Loader2 className="size-3.5 animate-spin mr-1.5" /> : <Play className="size-3.5 mr-1.5" />}
          Simulate Path
        </Button>

        {steps && (
          <ol className="space-y-2 border-t border-border pt-3">
            {steps.map((step, i) => {
              const Icon = TYPE_ICON[step.nodeType] ?? Flag;
              return (
                <li key={`${step.nodeId}-${i}`} className="flex items-start gap-2.5 text-xs">
                  <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-muted">
                    <Icon className="size-3 text-muted-foreground" />
                  </span>
                  <div className="min-w-0">
                    <div className="font-medium">
                      {step.nodeType} <span className="font-mono text-muted-foreground">({step.nodeId})</span>
                    </div>
                    {step.branchTaken && (
                      <div className="text-[11px] text-primary">branch: {step.branchTaken}</div>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        )}

        <div className="border-t border-border pt-3 space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium">Browser Test Call ({firstCallPersona})</span>
            <span className="text-muted-foreground">{call.status}</span>
          </div>
          <div className="flex gap-2">
            {call.status === "idle" || call.status === "ended" || call.status === "error" ? (
              <Button size="sm" variant="outline" onClick={() => call.start()} className="w-full">
                <Phone className="size-3.5 mr-1.5" /> Start Voice Preview
              </Button>
            ) : (
              <Button size="sm" variant="destructive" onClick={() => call.stop()} className="w-full">
                <PhoneOff className="size-3.5 mr-1.5" /> Hang Up
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
