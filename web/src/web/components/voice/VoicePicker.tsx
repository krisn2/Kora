import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, Loader2, Search, X } from "lucide-react";
import { appFetch } from "../../lib/user-session";

export type VoiceOption = {
  id: string;
  name: string;
  provider?: string;
  language?: string;
};

type VoicePickerProps = {
  provider: string;
  value: string;
  onChange: (voiceId: string) => void;
  className?: string;
};

export function VoicePicker({ provider, value, onChange, className }: VoicePickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

  const voices = useQuery<{ voices: VoiceOption[] }>({
    queryKey: ["voices"],
    queryFn: async () => {
      const res = await appFetch("/api/app/voices");
      if (!res.ok) throw new Error("Failed to load voices");
      return res.json();
    },
  });

  const list = useMemo(
    () => (voices.data?.voices ?? []).filter((v) => !v.provider || v.provider === provider),
    [voices.data, provider],
  );
  const selected = list.find((v) => v.id === value) ?? null;
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter((v) =>
      [v.name, v.id, v.language, v.provider].filter(Boolean).join(" ").toLowerCase().includes(q),
    );
  }, [list, query]);

  return (
    <div className={`relative ${className ?? ""}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between rounded-md border border-border bg-card px-3 py-2 text-left text-sm outline-none focus:ring-2 focus:ring-ring/40"
      >
        <span className="min-w-0">
          <span className="block truncate font-medium">{selected?.name ?? (value || "Select a voice")}</span>
          <span className="block truncate text-xs text-muted-foreground">
            {selected ? [selected.provider, selected.language].filter(Boolean).join(" · ") : "Browse provider voices"}
          </span>
        </span>
        <ChevronDown className="ml-2 size-4 shrink-0 text-muted-foreground" />
      </button>

      {open && (
        <div className="absolute left-0 right-0 top-full z-50 mt-2 overflow-hidden rounded-lg border border-border bg-popover shadow-xl">
          <div className="flex items-center gap-2 border-b border-border px-3 py-2">
            <Search className="size-4 text-muted-foreground" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search voices..."
              className="w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            />
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded p-1 hover:bg-muted"
              aria-label="Close voice picker"
            >
              <X className="size-3.5" />
            </button>
          </div>
          <div className="max-h-60 overflow-y-auto p-1">
            {voices.isLoading && (
              <div className="flex items-center gap-2 px-3 py-4 text-xs text-muted-foreground">
                <Loader2 className="size-3.5 animate-spin" /> Loading voices...
              </div>
            )}
            {!voices.isLoading && filtered.length === 0 && (
              <div className="px-3 py-4 text-xs text-muted-foreground">No voices found for {provider}.</div>
            )}
            {filtered.map((voice) => (
              <button
                key={voice.id}
                type="button"
                onClick={() => {
                  onChange(voice.id);
                  setOpen(false);
                }}
                className="flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left hover:bg-muted"
              >
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium">{voice.name}</div>
                  <div className="truncate text-xs text-muted-foreground">
                    {[voice.language, voice.id].filter(Boolean).join(" · ")}
                  </div>
                </div>
                {voice.id === value && <Check className="size-3.5 text-success shrink-0" />}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
