import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "wouter";
import { PhoneIncoming, PhoneOutgoing, Search, RefreshCw, CircleAlert as AlertCircle } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { PageHeader } from "../../components/shell/page-header";
import { EmptyState } from "../../components/shell/empty-state";
import { SkeletonTable } from "../../components/shell/skeletons";
import { Button } from "../../components/ui/button";
import { formatRelative } from "../../lib/format";

type CallRow = {
  id: string;
  direction: string;
  from_number: string;
  to_number: string;
  status: string;
  is_test_call?: boolean;
  disposition: string | null;
  started_at: string;
  captured_state: Record<string, unknown> | null;
  health_status: string | null;
  estimated_cost_usd_cents: number | null;
};

export function UserCallsPage() {
  const [search, setSearch] = useState("");
  const [direction, setDirection] = useState<"all" | "inbound" | "outbound">("all");
  const [status, setStatus] = useState<"all" | "in-progress" | "completed" | "failed">("all");

  const calls = useQuery({
    queryKey: ["app-calls"],
    queryFn: async () => {
      const res = await appFetch("/api/app/calls?limit=100");
      if (!res.ok) throw new Error(`calls failed (${res.status})`);
      return (await res.json()) as { calls: CallRow[] };
    },
    refetchInterval: 10_000,
  });

  const rows = useMemo(() => {
    const list = calls.data?.calls ?? [];
    const q = search.trim().toLowerCase();
    return list.filter((c) => {
      if (direction !== "all" && c.direction !== direction) return false;
      if (status !== "all" && c.status !== status) return false;
      if (q) {
        const hay = `${c.from_number} ${c.to_number} ${c.disposition ?? ""} ${c.id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [calls.data, search, direction, status]);

  return (
    <div className="space-y-6 page-enter">
      <PageHeader
        title="Calls"
        description="Inbound and outbound call history with dispositions, health status, and captured state."
      />

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="size-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by phone, ID, or disposition..."
            className="w-full rounded-lg border border-border bg-background pl-9 pr-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
          />
        </div>

        <select
          value={direction}
          onChange={(e) => setDirection(e.target.value as typeof direction)}
          className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
        >
          <option value="all">All directions</option>
          <option value="inbound">Inbound</option>
          <option value="outbound">Outbound</option>
        </select>

        <select
          value={status}
          onChange={(e) => setStatus(e.target.value as typeof status)}
          className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
        >
          <option value="all">All statuses</option>
          <option value="in-progress">In progress</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      {calls.isLoading && <SkeletonTable rows={6} columns={5} />}

      {calls.isError && (
        <EmptyState
          title="Couldn't load calls"
          description="Check your connection or API server status."
          icon={AlertCircle}
          action={
            <Button size="sm" variant="outline" onClick={() => calls.refetch()}>
              <RefreshCw className="size-3.5 mr-1.5" /> Retry
            </Button>
          }
        />
      )}

      {!calls.isLoading && !calls.isError && rows.length === 0 && (
        <EmptyState
          title="No calls match"
          description="Calls from Twilio/Plivo/Exotel webhooks or outbound campaigns will appear here."
          icon={PhoneIncoming}
        />
      )}

      {rows.length > 0 && (
        <div className="card-kora overflow-hidden">
          <table className="w-full text-sm">
            <thead className="border-b border-border bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-medium">Direction / Number</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Disposition</th>
                <th className="px-4 py-3 font-medium">Health</th>
                <th className="px-4 py-3 font-medium text-right">When</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((c) => {
                const peer = c.direction === "inbound" ? c.from_number : c.to_number;
                return (
                  <tr key={c.id} className="hover:bg-muted/30">
                    <td className="px-4 py-3">
                      <Link href={appPath(`/calls/${c.id}`)} className="flex items-center gap-2 font-medium hover:underline">
                        {c.direction === "inbound" ? (
                          <PhoneIncoming className="size-3.5 text-primary" />
                        ) : (
                          <PhoneOutgoing className="size-3.5 text-muted-foreground" />
                        )}
                        <span className="font-mono">{peer}</span>
                        {c.is_test_call && (
                          <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300">
                            Demo
                          </span>
                        )}
                      </Link>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{c.status}</td>
                    <td className="px-4 py-3">{c.disposition ?? "—"}</td>
                    <td className="px-4 py-3 text-xs text-muted-foreground">{c.health_status ?? "—"}</td>
                    <td className="px-4 py-3 text-right text-xs text-muted-foreground">
                      {formatRelative(c.started_at)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

