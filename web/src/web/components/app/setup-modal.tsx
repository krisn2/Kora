import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Building2, FlaskConical, Loader as Loader2, Rocket } from "lucide-react";
import { toast } from "sonner";
import { appFetch } from "../../lib/user-session";
import { useUser } from "./user-shell";
import { Button } from "../ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";
import { Input } from "../ui/input";
import { Label } from "../ui/label";

export function SetupModal({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { me } = useUser();
  const queryClient = useQueryClient();
  const [name, setName] = useState(me.org.name ?? "");
  const [timezone, setTimezone] = useState(me.org.timezone ?? "America/New_York");
  const [countryCode, setCountryCode] = useState(me.org.country_code ?? "US");
  const [enableTestMode, setEnableTestMode] = useState(true);

  const finish = useMutation({
    mutationFn: async () => {
      if (!name.trim()) throw new Error("Please enter your company or agency name.");
      const res = await appFetch("/api/app/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          timezone,
          country_code: countryCode,
        }),
      });
      if (!res.ok) throw new Error(`Settings update failed (${res.status})`);
      if (enableTestMode) {
        await appFetch("/api/app/compliance/test-mode", { method: "POST" });
      }
      await appFetch("/api/app/onboarding", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          steps: {
            configure_business: true,
            enable_agent: true,
            test_call: enableTestMode,
          },
          dismissed: true,
        }),
      });
    },
    onSuccess: () => {
      toast.success("Workspace configured");
      void queryClient.invalidateQueries({ queryKey: ["app-me"] });
      void queryClient.invalidateQueries({ queryKey: ["app-onboarding"] });
      onOpenChange(false);
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to save setup"),
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Rocket className="size-4 text-primary" />
            Set up your voice workspace
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-4 py-2">
          <div className="space-y-1.5">
            <Label htmlFor="setup-org-name" className="flex items-center gap-1.5">
              <Building2 className="size-3.5 text-muted-foreground" />
              Company / Agency Name
            </Label>
            <Input
              id="setup-org-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Acme Solutions"
            />
            <p className="text-[11px] text-muted-foreground">
              Your voice agents speak this name in greetings and caller confirmations.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="setup-country">Country</Label>
              <select
                id="setup-country"
                value={countryCode}
                onChange={(e) => setCountryCode(e.target.value)}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              >
                <option value="US">United States</option>
                <option value="IN">India</option>
                <option value="GB">United Kingdom</option>
                <option value="CA">Canada</option>
                <option value="AU">Australia</option>
              </select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="setup-tz">Default Timezone</Label>
              <select
                id="setup-tz"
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
          </div>

          <label className="flex items-start gap-3 rounded-lg border border-border bg-muted/30 p-3 cursor-pointer">
            <input
              type="checkbox"
              checked={enableTestMode}
              onChange={(e) => setEnableTestMode(e.target.checked)}
              className="mt-1"
            />
            <div className="space-y-0.5 text-xs">
              <div className="font-medium flex items-center gap-1.5">
                <FlaskConical className="size-3.5 text-primary" />
                Enable 24-hour calling-window test mode
              </div>
              <p className="text-muted-foreground">
                Lets you place internal test calls outside calling hours. DNC rules remain active and cannot be bypassed.
              </p>
            </div>
          </label>
        </div>

        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Skip for now
          </Button>
          <Button onClick={() => finish.mutate()} disabled={finish.isPending}>
            {finish.isPending && <Loader2 className="size-3.5 animate-spin mr-1.5" />}
            Save &amp; Continue
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
