import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Building2, FlaskConical, PhoneForwarded, Settings, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { useUser } from "../../components/app/user-shell";
import { appFetch, signOutToLogin } from "../../lib/user-session";
import { formatTimeRemaining } from "../../lib/format";
import { PageHeader } from "../../components/shell/page-header";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";

export function UserSettingsPage() {
  const { me } = useUser();
  const queryClient = useQueryClient();

  const [name, setName] = useState(me.org.name ?? "");
  const [countryCode, setCountryCode] = useState(me.org.country_code ?? "US");
  const [timezone, setTimezone] = useState(me.org.timezone ?? "America/New_York");
  const [humanTransfer, setHumanTransfer] = useState(me.org.human_transfer_number ?? "");
  const [webhookUrl, setWebhookUrl] = useState(me.org.webhook_url ?? "");
  const [closeConfirm, setCloseConfirm] = useState("");

  useEffect(() => {
    setName(me.org.name ?? "");
    setCountryCode(me.org.country_code ?? "US");
    setTimezone(me.org.timezone ?? "America/New_York");
    setHumanTransfer(me.org.human_transfer_number ?? "");
    setWebhookUrl(me.org.webhook_url ?? "");
  }, [me.org]);

  const save = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim() || null,
          country_code: countryCode,
          timezone,
          human_transfer_number: humanTransfer.trim() || null,
          webhook_url: webhookUrl.trim() || null,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Save failed (${res.status})`);
    },
    onSuccess: () => {
      toast.success("Settings updated");
      void queryClient.invalidateQueries({ queryKey: ["app-me"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to save settings"),
  });

  const enableTestMode = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/compliance/test-mode", { method: "POST" });
      if (!res.ok) throw new Error(`Failed (${res.status})`);
      return res.json();
    },
    onSuccess: () => {
      toast.success("24h calling-window test mode enabled");
      void queryClient.invalidateQueries({ queryKey: ["app-me"] });
    },
  });

  const closeOrg = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/org/close", { method: "POST" });
      if (!res.ok) throw new Error("Failed to close workspace");
    },
    onSuccess: async () => {
      toast.success("Organization closed");
      await signOutToLogin();
    },
  });

  const testLeft = me.org.calling_window_test_mode_until
    ? formatTimeRemaining(me.org.calling_window_test_mode_until)
    : null;
  const expectedPhrase = (me.org.name ?? "").trim() || "CLOSE";

  return (
    <div className="space-y-8 page-enter max-w-3xl">
      <PageHeader title="Settings" description="Workspace profile, human handoff target, and compliance mode." />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
        className="card-kora p-6 space-y-5"
      >
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Building2 className="size-4 text-muted-foreground" /> Organization Profile
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Company Name</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Agency" />
          </div>
          <div className="space-y-1.5">
            <Label>Country</Label>
            <select
              value={countryCode}
              onChange={(e) => setCountryCode(e.target.value)}
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="US">United States</option>
              <option value="IN">India</option>
              <option value="GB">United Kingdom</option>
              <option value="CA">Canada</option>
            </select>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Timezone</Label>
            <select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="America/New_York">America/New_York</option>
              <option value="America/Los_Angeles">America/Los_Angeles</option>
              <option value="Asia/Kolkata">Asia/Kolkata</option>
              <option value="Europe/London">Europe/London</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <Label className="flex items-center gap-1.5">
              <PhoneForwarded className="size-3.5 text-muted-foreground" /> Human Transfer Fallback (E.164)
            </Label>
            <Input value={humanTransfer} onChange={(e) => setHumanTransfer(e.target.value)} placeholder="+14155550199" />
          </div>
        </div>

        <Button type="submit" disabled={save.isPending}>
          <Settings className="size-4 mr-1.5" /> Save Settings
        </Button>
      </form>

      <div className="card-kora p-6 space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <FlaskConical className="size-4 text-primary" /> Calling-Window Test Mode
            </h2>
            <p className="text-xs text-muted-foreground">
              Self-expiring 24-hour calling-window bypass for internal QA. DNC checks always stay active.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => enableTestMode.mutate()} disabled={enableTestMode.isPending}>
            {testLeft ? `Active (${testLeft} left) · Renew 24h` : "Enable 24h Test Mode"}
          </Button>
        </div>
      </div>

      <div className="card-kora border-destructive/30 p-6 space-y-3">
        <h2 className="text-sm font-semibold text-destructive flex items-center gap-2">
          <TriangleAlert className="size-4" /> Danger Zone — Close Workspace
        </h2>
        <p className="text-xs text-muted-foreground">
          Type <code className="font-mono font-semibold">{expectedPhrase}</code> to close this organization.
        </p>
        <div className="flex gap-3">
          <Input value={closeConfirm} onChange={(e) => setCloseConfirm(e.target.value)} placeholder={expectedPhrase} />
          <Button
            variant="destructive"
            disabled={closeConfirm.trim() !== expectedPhrase || closeOrg.isPending}
            onClick={() => closeOrg.mutate()}
          >
            Close Workspace
          </Button>
        </div>
      </div>
    </div>
  );
}

