import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Hash, Loader as Loader2, Plus, Trash2 } from "lucide-react";
import { appFetch } from "../../lib/user-session";
import { PageHeader } from "../../components/shell/page-header";
import { EmptyState } from "../../components/shell/empty-state";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { formatDate } from "../../lib/format";

type OrgPhoneNumber = {
  id: string;
  provider: "twilio" | "plivo" | "exotel";
  phone_number: string;
  source: string;
  status: string;
  created_at: string;
};

export function UserNumbersPage() {
  const queryClient = useQueryClient();
  const [provider, setProvider] = useState<"twilio" | "plivo" | "exotel">("twilio");
  const [phoneNumber, setPhoneNumber] = useState("");

  const numbers = useQuery({
    queryKey: ["app-numbers"],
    queryFn: async () => {
      const res = await appFetch("/api/app/numbers");
      if (!res.ok) throw new Error(`numbers failed (${res.status})`);
      return (await res.json()) as { numbers: OrgPhoneNumber[] };
    },
  });

  const addByo = useMutation({
    mutationFn: async () => {
      const res = await appFetch("/api/app/numbers/byo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, phone_number: phoneNumber.trim() }),
      });
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      if (!res.ok) throw new Error(data.detail ?? `Failed (${res.status})`);
      return data;
    },
    onSuccess: () => {
      toast.success("Phone number added");
      setPhoneNumber("");
      void queryClient.invalidateQueries({ queryKey: ["app-numbers"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to add number"),
  });

  const release = useMutation({
    mutationFn: async (id: string) => {
      const res = await appFetch(`/api/app/numbers/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`Release failed (${res.status})`);
    },
    onSuccess: () => {
      toast.success("Number released");
      void queryClient.invalidateQueries({ queryKey: ["app-numbers"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "Failed to release"),
  });

  const rows = numbers.data?.numbers ?? [];

  return (
    <div className="space-y-8 page-enter">
      <PageHeader
        title="Phone Numbers"
        description="Connect Twilio, Plivo, or Exotel phone numbers (E.164 format) for inbound and outbound calls."
      />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          addByo.mutate();
        }}
        className="card-kora p-5 grid gap-4 sm:grid-cols-[160px_1fr_auto] items-end"
      >
        <div className="space-y-1.5">
          <Label htmlFor="byo-provider">Provider</Label>
          <select
            id="byo-provider"
            value={provider}
            onChange={(e) => setProvider(e.target.value as typeof provider)}
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="twilio">Twilio</option>
            <option value="plivo">Plivo</option>
            <option value="exotel">Exotel</option>
          </select>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="byo-number">Phone Number (E.164)</Label>
          <Input
            id="byo-number"
            value={phoneNumber}
            onChange={(e) => setPhoneNumber(e.target.value)}
            placeholder="+14155550199"
            required
          />
        </div>

        <Button type="submit" disabled={addByo.isPending || !phoneNumber.trim()}>
          {addByo.isPending ? <Loader2 className="size-4 animate-spin mr-1.5" /> : <Plus className="size-4 mr-1.5" />}
          Connect Number
        </Button>
      </form>

      {rows.length === 0 && !numbers.isLoading ? (
        <EmptyState
          title="No phone numbers connected"
          description="Add a BYO E.164 phone number above to bind inbound streams and caller IDs."
          icon={Hash}
        />
      ) : (
        <div className="card-kora divide-y divide-border">
          {rows.map((n) => (
            <div key={n.id} className="flex items-center justify-between px-5 py-3.5 text-sm">
              <div>
                <div className="font-mono font-medium">{n.phone_number}</div>
                <div className="text-xs text-muted-foreground">
                  {n.provider} · {n.source} · {n.status} · added {formatDate(n.created_at)}
                </div>
              </div>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => release.mutate(n.id)}
                disabled={release.isPending}
                aria-label={`Release ${n.phone_number}`}
              >
                <Trash2 className="size-4 text-muted-foreground hover:text-destructive" />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

