import { useQuery } from "@tanstack/react-query";
import { Gauge, Phone, Clock, ShieldCheck } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { PageHeader } from "../../components/shell/page-header";
import { SkeletonCards } from "../../components/shell/skeletons";

type UsageData = {
  rangeDays: number;
  planName: string;
  currency: string;
  calls: number;
  minutes: number;
  minuteLimit: number;
};

export function UserUsagePage() {
  const usageQuery = useQuery({
    queryKey: ["app-usage"],
    queryFn: async () => {
      const res = await appFetch("/api/app/billing/usage");
      if (!res.ok) throw new Error(`usage failed (${res.status})`);
      return (await res.json()) as UsageData;
    },
  });

  const usage = usageQuery.data;
  const pct = usage && usage.minuteLimit > 0 ? Math.min(100, Math.round((usage.minutes / usage.minuteLimit) * 100)) : 0;

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Usage & Quotas"
        description="Rolling 30-day call count, spoken minutes, and workspace plan quotas."
      />

      {usageQuery.isLoading && <SkeletonCards count={3} lines={3} />}

      {usage && (
        <div className="grid gap-5 md:grid-cols-3">
          <div className="card-kora p-5 space-y-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Gauge className="size-3.5" /> Active Plan
            </div>
            <div className="text-2xl font-bold capitalize">{usage.planName}</div>
            <div className="flex items-center gap-1.5 text-xs text-success">
              <ShieldCheck className="size-3.5" /> Active &amp; compliant
            </div>
          </div>

          <div className="card-kora p-5 space-y-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Phone className="size-3.5" /> Calls ({usage.rangeDays}d)
            </div>
            <div className="text-2xl font-bold">{usage.calls.toLocaleString()}</div>
            <p className="text-xs text-muted-foreground">Inbound &amp; outbound calls in current window.</p>
          </div>

          <div className="card-kora p-5 space-y-2">
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Clock className="size-3.5" /> Spoken Minutes ({usage.rangeDays}d)
            </div>
            <div className="text-2xl font-bold">{usage.minutes} min</div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
            </div>
            <div className="flex justify-between text-[11px] text-muted-foreground">
              <span>{usage.minutes} used</span>
              <span>{usage.minuteLimit} limit</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

