import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Loader as Loader2, Phone, Plus, Search, Trash2, Users } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { PageHeader } from "../../components/shell/page-header";
import { EmptyState } from "../../components/shell/empty-state";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { formatRelative } from "../../lib/format";

type LeadRow = {
  id: string;
  phone: string;
  name: string | null;
  status: string;
  source: string;
  fields: Record<string, string>;
  last_activity_at: string;
};

type ApiKeyRow = {
  id: string;
  label: string;
  created_at: string;
  revoked_at: string | null;
};

export function UserLeadsPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [company, setCompany] = useState("");
  const [createdApiKey, setCreatedApiKey] = useState<string | null>(null);

  const leads = useQuery({
    queryKey: ["app-leads"],
    queryFn: async () => {
      const res = await appFetch("/api/app/leads");
      if (!res.ok) throw new Error(`leads failed (${res.status})`);
      return (await res.json()) as { leads: LeadRow[] };
    },
  });

  const apiKeys = useQuery({
    queryKey: ["app-lead-keys"],
    queryFn: async () => {
      const res = await appFetch("/api/app/leads/api-keys");
      if (!res.ok) throw new Error(`keys failed (${res.status})`);
      return (await res.json()) as { keys: ApiKeyRow[] };
    },
  });

  const createLead = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/leads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phone: phone.trim(),
          name: name.trim() || null,
          fields: company.trim() ? { company: company.trim() } : {},
        }),
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Failed (${res.status})`);
      return data;
    },
    onSuccess: () => {
      toast.success("Lead saved");
      setPhone("");
      setName("");
      setCompany("");
      void queryClient.invalidateQueries({ queryKey: ["app-leads"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to add lead"),
  });

  const callNow = useMutation({
    mutationFn: async (leadId: string) => {
      const res = await appFetch(`/api/app/leads/${encodeURIComponent(leadId)}/call-now`, {
        method: "POST",
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: { reason?: string } | string };
      if (!res.ok) {
        const reason =
          typeof data.detail === "object" && data.detail
            ? data.detail.reason
            : typeof data.detail === "string"
              ? data.detail
              : `Call blocked (${res.status})`;
        throw new Error(reason);
      }
      return data;
    },
    onSuccess: () => {
      toast.success("Outbound call queued");
      void queryClient.invalidateQueries({ queryKey: ["app-calls"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Could not place call"),
  });

  const mintKey = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/leads/api-keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label: `Webhook Ingest ${new Date().toLocaleDateString()}` }),
      });
      if (!res.ok) throw new Error(`Key creation failed (${res.status})`);
      return (await res.json()) as { key: string };
    },
    onSuccess: (data) => {
      setCreatedApiKey(data.key);
      void queryClient.invalidateQueries({ queryKey: ["app-lead-keys"] });
    },
  });

  const revokeKey = useMutation({
    mutationFn: async (id: string) => {
      await appFetch(`/api/app/leads/api-keys/${encodeURIComponent(id)}`, { method: "DELETE" });
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["app-lead-keys"] }),
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (leads.data?.leads ?? []).filter((l) => {
      if (!q) return true;
      return `${l.name ?? ""} ${l.phone} ${l.status} ${JSON.stringify(l.fields)}`.toLowerCase().includes(q);
    });
  }, [leads.data, search]);

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Leads & Intake"
        description="Manage contacts, trigger compliance-gated outbound calls, and issue lead ingestion API keys."
      />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          createLead.mutate();
        }}
        className="card-kora p-5 grid gap-4 sm:grid-cols-[1fr_1fr_1fr_auto] items-end"
      >
        <div className="space-y-1.5">
          <Label>Phone (E.164)</Label>
          <Input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+14155550101" required />
        </div>
        <div className="space-y-1.5">
          <Label>Full Name</Label>
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Jordan Lee" />
        </div>
        <div className="space-y-1.5">
          <Label>Company</Label>
          <Input value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Northwind LLC" />
        </div>
        <Button type="submit" disabled={createLead.isPending || !phone.trim()}>
          {createLead.isPending ? <Loader2 className="size-4 animate-spin mr-1.5" /> : <Plus className="size-4 mr-1.5" />}
          Add Lead
        </Button>
      </form>

      <div className="relative max-w-sm">
        <Search className="size-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search leads..."
          className="w-full rounded-lg border border-border bg-background pl-9 pr-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
        />
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          title="No leads yet"
          description="Add a lead manually above or send leads via POST /api/leads/ingest."
          icon={Users}
        />
      ) : (
        <div className="card-kora overflow-hidden">
          <table className="w-full text-sm">
            <thead className="border-b border-border bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-medium">Name / Phone</th>
                <th className="px-4 py-3 font-medium">Source</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Activity</th>
                <th className="px-4 py-3 font-medium text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {filtered.map((lead) => (
                <tr key={lead.id}>
                  <td className="px-4 py-3">
                    <div className="font-medium">{lead.name || "Unnamed"}</div>
                    <div className="font-mono text-xs text-muted-foreground">{lead.phone}</div>
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">{lead.source}</td>
                  <td className="px-4 py-3">{lead.status}</td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">
                    {formatRelative(lead.last_activity_at)}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={callNow.isPending}
                      onClick={() => callNow.mutate(lead.id)}
                    >
                      <Phone className="size-3.5 mr-1.5" /> Call Now
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card-kora p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <KeyRound className="size-4 text-muted-foreground" />
              Lead Ingest API Keys
            </h2>
            <p className="text-xs text-muted-foreground">
              Authenticate external CRM forms via <code className="font-mono">Authorization: Bearer &lt;key&gt;</code> on{" "}
              <code className="font-mono">POST /api/leads/ingest</code>.
            </p>
          </div>
          <Button size="sm" variant="outline" onClick={() => mintKey.mutate()} disabled={mintKey.isPending}>
            Generate Key
          </Button>
        </div>

        {createdApiKey && (
          <div className="rounded-md border border-primary/30 bg-primary/5 p-3 text-xs">
            Copy this key now (shown once): <code className="font-mono font-semibold">{createdApiKey}</code>
          </div>
        )}

        <div className="divide-y divide-border">
          {(apiKeys.data?.keys ?? []).map((k) => (
            <div key={k.id} className="flex items-center justify-between py-2 text-xs">
              <div>
                <span className="font-medium">{k.label}</span>
                <span className="ml-2 text-muted-foreground">
                  {k.revoked_at ? "Revoked" : "Active"} · {formatRelative(k.created_at)}
                </span>
              </div>
              {!k.revoked_at && (
                <button
                  type="button"
                  onClick={() => revokeKey.mutate(k.id)}
                  className="text-muted-foreground hover:text-destructive"
                  aria-label="Revoke key"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

