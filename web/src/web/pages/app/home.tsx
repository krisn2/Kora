import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "wouter";
import { Phone, Clock, ShieldAlert, Bot, GitBranch, Users, FlaskConical, Rocket } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { useUser } from "../../components/app/user-shell";
import { SetupModal } from "../../components/app/setup-modal";
import { PageHeader } from "../../components/shell/page-header";
import { StatCard } from "../../components/charts/stat-card";
import { BreakdownList } from "../../components/charts/breakdown-list";
import { SkeletonCards } from "../../components/shell/skeletons";
import { Button } from "../../components/ui/button";
import { resolveTestModeState } from "../../lib/test-mode-onboarding";
import { formatRelative, formatTimeRemaining } from "../../lib/format";

type AnalyticsData = {
  totalCalls: number;
  totalMinutes: number;
  dispositionBreakdown: Record<string, number>;
  intentBreakdown: Record<string, number>;
  healthBreakdown: Record<string, number>;
  guardrailEventCount: number;
};

type CallSummary = {
  id: string;
  direction: string;
  from_number: string;
  to_number: string;
  status: string;
  disposition: string | null;
  started_at: string;
};

export function UserHomePage() {
  const { me } = useUser();
  const [setupOpen, setSetupOpen] = useState(me.needsOnboarding);

  const analytics = useQuery({
    queryKey: ["app-analytics", 30],
    queryFn: async () => {
      const res = await appFetch("/api/app/analytics?days=30");
      if (!res.ok) throw new Error(`analytics failed (${res.status})`);
      return (await res.json()) as AnalyticsData;
    },
  });

  const calls = useQuery({
    queryKey: ["app-calls-recent"],
    queryFn: async () => {
      const res = await appFetch("/api/app/calls?limit=8");
      if (!res.ok) throw new Error(`calls failed (${res.status})`);
      return (await res.json()) as { calls: CallSummary[] };
    },
  });

  const testMode = resolveTestModeState(me.org.calling_window_test_mode_until);
  const testModeLeft = me.org.calling_window_test_mode_until
    ? formatTimeRemaining(me.org.calling_window_test_mode_until)
    : null;

  const data = analytics.data;

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title={`Welcome back${me.org.name ? `, ${me.org.name}` : ""}`}
        description="Monitor live calls, compliance status, agent performance, and follow-up workflows."
        actions={
          <div className="flex items-center gap-2">
            {testMode.active && testModeLeft && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-600 dark:text-amber-400">
                <FlaskConical className="size-3.5" />
                Test mode ({testModeLeft} left)
              </span>
            )}
            <Link href={appPath("/agents/agency-inbound-receptionist")}>
              <Button size="sm">
                <Phone className="size-3.5 mr-1.5" />
                Start Demo Call
              </Button>
            </Link>
            <Button size="sm" variant="outline" onClick={() => setSetupOpen(true)}>
              <Rocket className="size-3.5 mr-1.5" />
              Workspace Setup
            </Button>
          </div>
        }
      />

      <SetupModal open={setupOpen} onOpenChange={setSetupOpen} />

      {analytics.isLoading && <SkeletonCards count={4} lines={2} />}

      {data && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Total Calls (30d)" value={String(data.totalCalls)} />
          <StatCard label="Minutes Spoken (30d)" value={`${data.totalMinutes} min`} />
          <StatCard label="Guardrail Flags" value={String(data.guardrailEventCount)} />
          <StatCard
            label="Healthy Calls"
            value={String(data.healthBreakdown.healthy ?? 0)}
            hint="Verified without silent failures"
          />
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <BreakdownList title="Dispositions (30d)" counts={data?.dispositionBreakdown ?? {}} />
        <BreakdownList title="Caller Intents (30d)" counts={data?.intentBreakdown ?? {}} />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link href={appPath("/agents")} className="card-kora card-lift p-4 block space-y-1.5">
          <Bot className="size-4 text-primary" />
          <div className="text-sm font-medium">Voice Agents</div>
          <p className="text-xs text-muted-foreground">Tune personas, tools, and test via browser mic.</p>
        </Link>
        <Link href={appPath("/leads")} className="card-kora card-lift p-4 block space-y-1.5">
          <Users className="size-4 text-primary" />
          <div className="text-sm font-medium">Leads &amp; Intake</div>
          <p className="text-xs text-muted-foreground">Trigger outbound calls or manage lead API keys.</p>
        </Link>
        <Link href={appPath("/workflows")} className="card-kora card-lift p-4 block space-y-1.5">
          <GitBranch className="size-4 text-primary" />
          <div className="text-sm font-medium">Workflows</div>
          <p className="text-xs text-muted-foreground">Edit LangGraph follow-up flows with locked DNC guards.</p>
        </Link>
        <Link href={appPath("/calls")} className="card-kora card-lift p-4 block space-y-1.5">
          <Phone className="size-4 text-primary" />
          <div className="text-sm font-medium">Call Logs</div>
          <p className="text-xs text-muted-foreground">Inspect transcripts, captured facts, and tool calls.</p>
        </Link>
      </div>

      <div className="card-kora p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold flex items-center gap-2">
            <Clock className="size-4 text-muted-foreground" />
            Recent Calls
          </h2>
          <Link href={appPath("/calls")} className="text-xs text-primary hover:underline">
            View all
          </Link>
        </div>

        {(calls.data?.calls ?? []).length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-xs text-muted-foreground">
            <ShieldAlert className="size-4" />
            No calls recorded yet. Open an Agent to run a live voice sandbox test!
          </div>
        ) : (
          <div className="divide-y divide-border">
            {(calls.data?.calls ?? []).map((call) => (
              <Link
                key={call.id}
                href={appPath(`/calls/${call.id}`)}
                className="flex items-center justify-between py-2.5 text-sm hover:bg-muted/30 px-2 rounded"
              >
                <div>
                  <span className="font-mono text-xs">{call.direction === "inbound" ? call.from_number : call.to_number}</span>
                  <span className="ml-2 text-xs text-muted-foreground">({call.direction})</span>
                </div>
                <div className="flex items-center gap-3 text-xs">
                  <span className="text-muted-foreground">{call.disposition ?? call.status}</span>
                  <span className="text-muted-foreground">{formatRelative(call.started_at)}</span>
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

