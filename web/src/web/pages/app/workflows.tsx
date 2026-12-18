import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useRoute } from "wouter";
import {
  ReactFlow,
  Background,
  Controls,
  addEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ArrowLeft, GitBranch, Loader as Loader2, Play, Save, Sparkles, Plus } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { PageHeader } from "../../components/shell/page-header";
import { SkeletonCards } from "../../components/shell/skeletons";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Switch } from "../../components/ui/switch";
import { WorkflowNode } from "../../components/canvas/WorkflowNode";
import { BranchEdge } from "../../components/canvas/BranchEdge";
import { NodePalette } from "../../components/canvas/NodePalette";
import { NodeConfigPanel } from "../../components/canvas/NodeConfigPanel";
import { FlowPreviewPanel } from "../../components/workflow-preview/FlowPreviewPanel";
import type { WorkflowGraph, WorkflowNodeType } from "../../components/canvas/types";

type WorkflowItem = {
  id: string;
  name: string;
  description: string;
  graph: WorkflowGraph;
  enabled: boolean;
  hasCustomGraph: boolean;
};

type WorkflowRun = {
  id: string;
  template_key: string;
  status: string;
  current_node_id: string | null;
  created_at: string;
};

const nodeTypes = { workflow: WorkflowNode };
const edgeTypes = { branch: BranchEdge };
const LOCKED_EXCLUDED: WorkflowNodeType[] = ["dncCheck", "callingWindowCheck"];

const DEFAULT_CONFIGS: Record<WorkflowNodeType, Record<string, unknown>> = {
  trigger: { event: "lead_submitted" },
  wait: { delayMinutes: 60 },
  call: { persona: "agency-lead-qualifier" },
  conditionalSplit: { outcomes: ["interested", "no-answer", "not-interested"] },
  sms: { template: "Hi {{caller_name}}, following up on our call." },
  addToDnc: { reason: "caller opted out" },
  webhook: { url: "" },
  dncCheck: {},
  callingWindowCheck: {},
};

function toFlow(graph: WorkflowGraph) {
  const nodes: Node[] = graph.nodes.map((n) => ({
    id: n.id,
    type: "workflow",
    position: n.position,
    data: { nodeType: n.type, config: n.config, locked: n.locked },
    draggable: !n.locked,
    deletable: !n.locked,
  }));
  const edges: Edge[] = graph.edges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    type: "branch",
    data: { branch: e.branch ?? undefined },
    label: e.branch || undefined,
  }));
  return { nodes, edges };
}

function toGraph(nodes: Node[], edges: Edge[]): WorkflowGraph {
  return {
    nodes: nodes.map((n) => ({
      id: n.id,
      type: (n.data as { nodeType: WorkflowNodeType }).nodeType,
      position: n.position,
      config: (n.data as { config: Record<string, unknown> }).config as WorkflowGraph["nodes"][number]["config"],
      locked: Boolean((n.data as { locked?: boolean }).locked),
    })),
    edges: edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      branch: ((e.data as { branch?: string } | undefined)?.branch ?? (e.label as string | undefined)) || null,
    })),
  };
}

function WorkflowEditor({ item }: { item: WorkflowItem }) {
  const queryClient = useQueryClient();
  const [, setLocation] = useLocation();
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [enabled, setEnabled] = useState(item.enabled);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState("");

  useEffect(() => {
    const flow = toFlow(item.graph);
    setNodes(flow.nodes);
    setEdges(flow.edges);
    setEnabled(item.enabled);
    setSelectedNodeId(null);
  }, [item.id, item.graph, item.enabled, setNodes, setEdges]);

  const onConnect = useCallback(
    (conn: Connection) => {
      setEdges((eds) =>
        addEdge(
          {
            ...conn,
            type: "branch",
            data: {},
          },
          eds,
        ),
      );
    },
    [setEdges],
  );

  function addNode(nodeType: WorkflowNodeType) {
    const id = `${nodeType}-${Date.now().toString(36)}`;
    setNodes((nds) => [
      ...nds,
      {
        id,
        type: "workflow",
        position: { x: 240 + nds.length * 20, y: 180 + nds.length * 25 },
        data: { nodeType, config: { ...DEFAULT_CONFIGS[nodeType] }, locked: false },
      },
    ]);
    setSelectedNodeId(id);
  }

  const save = useMutation({
    mutationFn: async () => {
      const custom_graph = toGraph(nodes, edges);
      const res = await appFetch(`/api/app/workflows/${encodeURIComponent(item.id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled, custom_graph }),
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Save failed (${res.status})`);
    },
    onSuccess: () => {
      toast.success("Workflow saved");
      void queryClient.invalidateQueries({ queryKey: ["app-workflows"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to save workflow"),
  });

  const aiDraft = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/workflows/ai-draft", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ description: draftPrompt.trim() }),
      });
      const data = (await res.json().catch(() => ({}))) as { graph?: WorkflowGraph; detail?: string };
      if (!res.ok || !data.graph) throw new Error(data.detail ?? "Draft failed");
      return data.graph;
    },
    onSuccess: (graph) => {
      const flow = toFlow(graph);
      setNodes(flow.nodes);
      setEdges(flow.edges);
      toast.success("AI draft loaded into canvas (DNC & Calling Window guards kept locked)");
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "AI draft failed"),
  });

  const runNow = useMutation({
    mutationFn: async () => {
      const res = await appFetch(`/api/app/workflows/${encodeURIComponent(item.id)}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ context: { source: "manual-ui" } }),
      });
      if (!res.ok) throw new Error(`Run failed (${res.status})`);
      return (await res.json()) as { run: { id: string; status: string } };
    },
    onSuccess: (data) => {
      toast.success(`Workflow run started (${data.run.id})`);
      void queryClient.invalidateQueries({ queryKey: ["app-workflow-runs"] });
    },
  });

  const selectedNode = nodes.find((n) => n.id === selectedNodeId);

  return (
    <div className="space-y-4 page-enter">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setLocation(appPath("/workflows"))}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-3.5" /> All Workflows
        </button>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-xs mr-2">
            <Switch checked={enabled} onCheckedChange={setEnabled} />
            <span>{enabled ? "Active" : "Paused"}</span>
          </label>
          <Button size="sm" variant="outline" onClick={() => setPreviewOpen((v) => !v)}>
            <Play className="size-3.5 mr-1.5" /> Dry Run
          </Button>
          <Button size="sm" variant="outline" onClick={() => runNow.mutate()} disabled={runNow.isPending}>
            Start Run
          </Button>
          <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? <Loader2 className="size-3.5 animate-spin mr-1.5" /> : <Save className="size-3.5 mr-1.5" />}
            Save Flow
          </Button>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (draftPrompt.trim().length >= 5) aiDraft.mutate();
        }}
        className="flex gap-2"
      >
        <Input
          value={draftPrompt}
          onChange={(e) => setDraftPrompt(e.target.value)}
          placeholder="Describe a workflow to AI-draft (e.g. 'Call new lead immediately, wait 2h if no answer, then send SMS')..."
          className="flex-1"
        />
        <Button type="submit" variant="secondary" disabled={aiDraft.isPending || draftPrompt.trim().length < 5}>
          {aiDraft.isPending ? <Loader2 className="size-4 animate-spin mr-1.5" /> : <Sparkles className="size-4 mr-1.5" />}
          AI Draft
        </Button>
      </form>

      <div className="card-kora flex h-[560px] overflow-hidden">
        <NodePalette onAddNode={addNode} excludeTypes={LOCKED_EXCLUDED} />

        <div className="flex-1 h-full bg-muted/20">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            onNodeClick={(_e, node) => setSelectedNodeId(node.id)}
            fitView
          >
            <Background />
            <Controls />
          </ReactFlow>
        </div>

        {selectedNode && (
          <div className="w-[280px] border-l border-border p-4 overflow-y-auto bg-background">
            <NodeConfigPanel
              nodeType={(selectedNode.data as { nodeType: WorkflowNodeType }).nodeType}
              config={(selectedNode.data as { config: Record<string, unknown> }).config}
              onUpdate={(nextCfg) => {
                setNodes((nds) =>
                  nds.map((n) => (n.id === selectedNode.id ? { ...n, data: { ...n.data, config: nextCfg } } : n)),
                );
              }}
            />
          </div>
        )}

        {previewOpen && (
          <FlowPreviewPanel
            templateKey={item.id}
            graph={toGraph(nodes, edges)}
            onClose={() => setPreviewOpen(false)}
          />
        )}
      </div>
    </div>
  );
}

export function UserWorkflowsPage() {
  const [, params] = useRoute<{ id: string }>(appPath("/workflows/:id"));
  const [, setLocation] = useLocation();
  const wfId = params?.id;

  const workflows = useQuery({
    queryKey: ["app-workflows"],
    queryFn: async () => {
      const res = await appFetch("/api/app/workflows");
      if (!res.ok) throw new Error(`workflows failed (${res.status})`);
      return (await res.json()) as { workflows: WorkflowItem[] };
    },
  });

  const runs = useQuery({
    queryKey: ["app-workflow-runs"],
    queryFn: async () => {
      const res = await appFetch("/api/app/workflow-runs");
      if (!res.ok) throw new Error(`runs failed (${res.status})`);
      return (await res.json()) as { runs: WorkflowRun[] };
    },
  });

  if (workflows.isLoading) return <SkeletonCards count={2} lines={3} />;

  const rows = workflows.data?.workflows ?? [];
  if (wfId) {
    const selected = rows.find((w) => w.id === wfId);
    if (selected) return <WorkflowEditor item={selected} />;
  }

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Workflows"
        description="Visual LangGraph follow-up flows with locked Do-Not-Call and calling-window compliance guards."
      />

      <div className="grid gap-5 md:grid-cols-2">
        {rows.map((w) => (
          <div
            key={w.id}
            onClick={() => setLocation(appPath(`/workflows/${w.id}`))}
            className="card-kora card-lift p-5 cursor-pointer space-y-2"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-semibold text-sm">
                <GitBranch className="size-4 text-primary" />
                {w.name}
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  w.enabled ? "bg-success-soft text-success" : "bg-muted text-muted-foreground"
                }`}
              >
                {w.enabled ? "Active" : "Paused"}
              </span>
            </div>
            <p className="text-xs text-muted-foreground">{w.description}</p>
            <div className="text-[11px] text-muted-foreground flex items-center gap-2 pt-1">
              <span>{w.graph.nodes.length} nodes</span>
              <span>·</span>
              <span>{w.hasCustomGraph ? "Custom flow" : "Default template"}</span>
            </div>
          </div>
        ))}
      </div>

      <div className="card-kora p-5 space-y-3">
        <h2 className="text-sm font-semibold">Recent Workflow Runs</h2>
        {(runs.data?.runs ?? []).length === 0 ? (
          <p className="text-xs text-muted-foreground">
            Open any workflow above to customize its LangGraph flow or trigger a test run.
          </p>
        ) : (
          <div className="divide-y divide-border text-xs">
            {(runs.data?.runs ?? []).slice(0, 10).map((r) => (
              <div key={r.id} className="flex items-center justify-between py-2">
                <span className="font-mono">{r.id}</span>
                <span>{r.template_key}</span>
                <span className="text-muted-foreground">{r.status}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {rows.length === 0 && (
        <div className="text-xs text-muted-foreground flex items-center gap-1.5">
          <Plus className="size-3.5" /> Seeded templates will appear after API startup.
        </div>
      )}
    </div>
  );
}

