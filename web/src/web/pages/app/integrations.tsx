import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader as Loader2, Plus, Send, Trash2, Webhook } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { useUser } from "../../components/app/user-shell";
import { PageHeader } from "../../components/shell/page-header";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { formatRelative } from "../../lib/format";

type IntegrationSummary = {
  id: string;
  provider: string;
  enabled: boolean;
  configuredKeys: string[];
  updatedAt: string;
};

export function UserIntegrationsPage() {
  const { me } = useUser();
  const queryClient = useQueryClient();
  const [webhookUrl, setWebhookUrl] = useState(me.org.webhook_url ?? "");
  const [provider, setProvider] = useState("webhook-crm");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [apiKey, setApiKey] = useState("");

  const integrations = useQuery({
    queryKey: ["app-integrations"],
    queryFn: async () => {
      const res = await appFetch("/api/app/integrations");
      if (!res.ok) throw new Error(`integrations failed (${res.status})`);
      return (await res.json()) as { integrations: IntegrationSummary[] };
    },
  });

  const saveWebhook = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ webhook_url: webhookUrl.trim() || null }),
      });
      if (!res.ok) throw new Error(`Failed (${res.status})`);
    },
    onSuccess: () => {
      toast.success("Workspace webhook saved");
      void queryClient.invalidateQueries({ queryKey: ["app-me"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Save failed"),
  });

  const testWebhook = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/webhooks/test", { method: "POST" });
      const data = (await res.json().catch(() => ({}))) as { detail?: string; outbox_id?: string };
      if (!res.ok) throw new Error(data.detail ?? `Failed (${res.status})`);
      return data;
    },
    onSuccess: (d) => toast.success(`Test event queued (${d.outbox_id})`),
    onError: (err) => toast.error(err instanceof Error ? err.message : "Test webhook failed"),
  });

  const saveCredential = useMutation({
    mutationFn: async () => {
      const credentials: Record<string, string> = {};
      if (endpointUrl.trim()) credentials.endpoint_url = endpointUrl.trim();
      if (apiKey.trim()) credentials.api_key = apiKey.trim();
      const res = await appFetch(`/api/app/integrations/${encodeURIComponent(provider)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ credentials, enabled: true }),
      });
      if (!res.ok) throw new Error(`Save failed (${res.status})`);
    },
    onSuccess: () => {
      toast.success("Encrypted CRM/webhook credentials saved");
      setEndpointUrl("");
      setApiKey("");
      void queryClient.invalidateQueries({ queryKey: ["app-integrations"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to save"),
  });

  const removeCred = useMutation({
    mutationFn: async (prov: string) => {
      await appFetch(`/api/app/integrations/${encodeURIComponent(prov)}`, { method: "DELETE" });
    },
    onSuccess: () => {
      toast.success("Integration removed");
      void queryClient.invalidateQueries({ queryKey: ["app-integrations"] });
    },
  });

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Webhooks & CRM Credentials"
        description="Configure post-call outbox webhooks and encrypted CRM connector credentials."
      />

      <div className="card-kora p-6 space-y-4">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Webhook className="size-4 text-primary" /> Workspace Event Webhook
        </div>
        <div className="flex flex-wrap gap-3">
          <Input
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
            placeholder="https://hooks.youragency.com/kora-events"
            className="flex-1 min-w-[260px]"
          />
          <Button onClick={() => saveWebhook.mutate()} disabled={saveWebhook.isPending}>
            Save URL
          </Button>
          <Button
            variant="outline"
            onClick={() => testWebhook.mutate()}
            disabled={testWebhook.isPending || !webhookUrl.trim()}
          >
            <Send className="size-3.5 mr-1.5" /> Send Test Event
          </Button>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          saveCredential.mutate();
        }}
        className="card-kora p-6 space-y-4"
      >
        <h2 className="text-sm font-semibold">Store Encrypted CRM / Calendar Credentials</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-1.5">
            <Label>Connector Name</Label>
            <select
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="webhook-crm">Generic Webhook CRM</option>
              <option value="hubspot">HubSpot Token</option>
              <option value="ghl">GoHighLevel Key</option>
              <option value="google-calendar">Calendar Webhook</option>
            </select>
          </div>
          <div className="space-y-1.5">
            <Label>Endpoint URL (optional)</Label>
            <Input value={endpointUrl} onChange={(e) => setEndpointUrl(e.target.value)} placeholder="https://..." />
          </div>
          <div className="space-y-1.5">
            <Label>API Key / Secret</Label>
            <Input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="Secret token"
              required
            />
          </div>
        </div>
        <Button type="submit" disabled={saveCredential.isPending}>
          {saveCredential.isPending ? <Loader2 className="size-4 animate-spin mr-1.5" /> : <Plus className="size-4 mr-1.5" />}
          Encrypt &amp; Save
        </Button>
      </form>

      {(integrations.data?.integrations ?? []).length > 0 && (
        <div className="card-kora divide-y divide-border">
          {(integrations.data?.integrations ?? []).map((item) => (
            <div key={item.id} className="flex items-center justify-between px-5 py-3.5 text-sm">
              <div className="space-y-0.5">
                <div className="font-medium flex items-center gap-2">
                  <CheckCircle2 className="size-4 text-success" />
                  {item.provider}
                </div>
                <div className="text-xs text-muted-foreground">
                  Keys: {item.configuredKeys.join(", ") || "none"} · updated {formatRelative(item.updatedAt)}
                </div>
              </div>
              <Button size="sm" variant="ghost" onClick={() => removeCred.mutate(item.provider)}>
                <Trash2 className="size-4 text-muted-foreground hover:text-destructive" />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

