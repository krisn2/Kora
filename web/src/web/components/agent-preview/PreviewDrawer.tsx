import { useCallback, useState } from "react";
import { Link } from "wouter";
import {
  Play,
  Loader as Loader2,
  Sparkles,
  Phone,
  PhoneOff,
  Mic,
  PhoneCall,
  RefreshCw,
  Send,
  Wrench,
  Hand,
} from "lucide-react";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "../ui/sheet";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "../ui/tabs";
import { AgentTestChat } from "../agent-test-chat";
import { CompiledPromptPanel } from "./CompiledPromptPanel";
import { VoiceOrb } from "./VoiceOrb";
import { useVoiceTestCall } from "../../hooks/useVoiceTestCall";
import { appPath } from "../../lib/route-base";

type PreviewDrawerProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  templateName: string;
  /** POSTs { messages, configOverride } — same contract on both admin/user routes. */
  chatFetchFn: (messages: { role: string; content: string }[]) => Promise<Response>;
  /** POSTs { configOverride, simulateFailover } to the test-call-token route
   * (same override contract as chatFetchFn) — issues the short-lived token
   * useVoiceTestCall needs to open the live voice WS. See
   * voice/test-call-tokens.ts. `simulateFailover` is Phase 3's "Simulate
   * provider failure" toggle, rendered/owned inside this drawer — the
   * caller just needs to forward whatever boolean it's given onto the POST
   * body. */
  testCallTokenFetchFn: (simulateFailover?: boolean) => Promise<Response>;
  /** Reuses each page's existing playPreview()/previewState/previewUrl (the
   * one-shot TTS "Hear it" logic) rather than duplicating fetch/auth here —
   * the drawer just presents it inside the Voice tab as a quick line-level
   * check, alongside the real full-duplex test call. Optional: the 2026-07-15
   * agent-page rebuild consolidated the merchant page down to a single voice
   * preview mechanism (VoicePicker's own inline play) and dropped this
   * duplicate "Hear it" affordance from the drawer there — omit all three to
   * hide the section entirely. Admin's dashboard/agents.tsx still passes
   * them and keeps the quick-check section, unchanged. */
  previewState?: "idle" | "loading" | "error";
  previewUrl?: string | null;
  onPlayPreview?: () => void;
  /** Misc-1: POSTs { phone, configOverride } to the test-call-phone route —
   * a real PSTN callback to the merchant's own number, testing this exact
   * in-progress form state. Optional: omit to hide the "call my phone"
   * section entirely (e.g. self-hosted deployments with no telephony set
   * up yet). */
  testCallPhoneFetchFn?: (phone: string) => Promise<Response>;
  /** Phase III / D2: POSTs { configOverride } to the compiled-prompt route and
   * resolves to { text, segments } — the exact prompt this form state ships to
   * the model, layer by layer. Paired with `configKey` (a serialization of the
   * same form state) so the panel knows when to re-compile and can diff the
   * result against the previous compile. Optional: omit both to hide the tab. */
  compiledPromptFetchFn?: () => Promise<Response>;
  configKey?: string;
};

/**
 * Right-side preview drawer — Voice tab now runs a real, backend-wired
 * full-duplex voice test call (AGENT-CONSOLE-UI-PLAN.md Phase 2): mic audio
 * streams to voice/test-call-stream.ts over a WebSocket and hits the actual
 * STT -> LLM -> TTS pipeline (same code path a live call uses), agent audio
 * streams back and plays in the browser. Text tab is the existing test-chat
 * sandbox.
 */
export function PreviewDrawer({
  open,
  onOpenChange,
  templateName,
  chatFetchFn,
  testCallTokenFetchFn,
  previewState,
  previewUrl,
  onPlayPreview,
  testCallPhoneFetchFn,
  compiledPromptFetchFn,
  configKey,
}: PreviewDrawerProps) {
  const [simulateFailover, setSimulateFailover] = useState(false);
  const tokenFetchWithFailoverFlag = useCallback(
    () => testCallTokenFetchFn(simulateFailover),
    [testCallTokenFetchFn, simulateFailover],
  );
  const call = useVoiceTestCall(tokenFetchWithFailoverFlag);
  const [simulatedSpeech, setSimulatedSpeech] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");

  function submitSimulatedSpeech(e: React.FormEvent) {
    e.preventDefault();
    const text = simulatedSpeech.trim();
    if (!text) return;
    call.sendText(text);
    setSimulatedSpeech("");
  }
  const [phoneCallState, setPhoneCallState] = useState<"idle" | "loading" | "error" | "sent">("idle");
  const [phoneCallError, setPhoneCallError] = useState<string | null>(null);

  async function startPhoneCallback() {
    if (!testCallPhoneFetchFn) return;
    setPhoneCallState("loading");
    setPhoneCallError(null);
    try {
      const res = await testCallPhoneFetchFn(phoneNumber.trim());
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error ?? `Call failed (${res.status})`);
      setPhoneCallState("sent");
    } catch (err) {
      setPhoneCallState("error");
      setPhoneCallError(err instanceof Error ? err.message : "Call failed");
    }
  }

  const orbState =
    call.status === "connecting"
      ? "thinking"
      : call.status === "speaking"
        ? "speaking"
        : call.status === "listening"
          ? "listening"
          : "idle";
  const orbLevel = call.status === "speaking" ? call.agentLevel : call.status === "listening" ? call.micLevel : 0;

  const callActive = call.status === "connecting" || call.status === "listening" || call.status === "speaking";

  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next && callActive) call.stop();
        onOpenChange(next);
      }}
    >
      <SheetContent className="w-full sm:max-w-md flex flex-col">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Sparkles className="size-4 text-primary" />
            Preview — {templateName}
          </SheetTitle>
          <SheetDescription>
            Tests your current, unsaved edits — not what's already saved.
          </SheetDescription>
        </SheetHeader>

        <Tabs defaultValue="voice" className="flex-1 flex flex-col px-4 pb-4">
          <TabsList className={`grid w-full ${compiledPromptFetchFn ? "grid-cols-3" : "grid-cols-2"}`}>
            <TabsTrigger value="voice">Voice</TabsTrigger>
            <TabsTrigger value="text">Text</TabsTrigger>
            {compiledPromptFetchFn && <TabsTrigger value="prompt">Prompt</TabsTrigger>}
          </TabsList>

          <TabsContent value="voice" className="flex-1 flex flex-col items-center justify-center gap-6 pt-6">
            <VoiceOrb state={orbState} level={orbLevel} />

            {callActive ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => call.interrupt()}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-sm font-medium hover:bg-muted transition-colors"
                >
                  <Hand className="size-4" aria-hidden />
                  Barge in
                </button>
                <button
                  type="button"
                  onClick={() => call.stop()}
                  className="inline-flex items-center gap-2 rounded-md bg-destructive text-destructive-foreground px-4 py-2 text-sm font-medium hover:bg-destructive/90 transition-colors"
                >
                  <PhoneOff className="size-4" aria-hidden />
                  End Demo Call
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => call.start()}
                className="inline-flex items-center gap-2 rounded-md bg-primary text-primary-foreground px-4 py-2 text-sm font-medium hover:bg-primary/90 transition-colors"
              >
                <Phone className="size-4" aria-hidden />
                Start Demo Call
              </button>
            )}

            {callActive && (
              <form onSubmit={submitSimulatedSpeech} className="w-full flex gap-2">
                <input
                  type="text"
                  value={simulatedSpeech}
                  onChange={(e) => setSimulatedSpeech(e.target.value)}
                  placeholder="Type simulated caller speech (no mic needed)..."
                  className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  disabled={!simulatedSpeech.trim()}
                  className="inline-flex items-center gap-1 rounded-md bg-secondary text-secondary-foreground px-3 py-2 text-xs font-medium hover:bg-secondary/80 disabled:opacity-50"
                >
                  <Send className="size-3.5" aria-hidden />
                  Send
                </button>
              </form>
            )}

            {callActive && !call.micActive && (
              <p className="text-[11px] text-amber-600 dark:text-amber-400 text-center max-w-xs">
                Microphone unavailable — use the simulated speech input above to talk to the agent.
              </p>
            )}

            {!callActive && (
              <label className="flex items-start gap-2 text-xs text-muted-foreground max-w-xs cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={simulateFailover}
                  onChange={(e) => setSimulateFailover(e.target.checked)}
                  className="mt-0.5 size-3.5 accent-primary"
                />
                <span>
                  Simulate provider failure — start this call already failed over to the next
                  provider in this agent's configured fallback order, so you can see it happen
                  without waiting for a real outage.
                </span>
              </label>
            )}

            <p className="text-xs text-muted-foreground text-center max-w-xs">
              {call.status === "connecting" && "Connecting — allow microphone access if prompted…"}
              {call.status === "listening" && "Listening — speak or type a message to test the agent."}
              {call.status === "speaking" && "Agent is speaking…"}
              {call.status === "idle" && "A real back-and-forth Demo Call with this agent over WebSocket, right in your browser."}
              {call.status === "ended" && "Demo call ended and saved to Calls."}
              {call.status === "error" && (call.errorMessage ?? "Test call failed.")}
            </p>

            {call.callId && (
              <Link
                href={appPath(`/calls/${call.callId}`)}
                onClick={() => onOpenChange(false)}
                className="text-xs font-medium text-primary hover:underline"
              >
                View saved demo call record ({call.callId})
              </Link>
            )}

            {call.failoverEvents.length > 0 && (
              <div className="w-full rounded-md border border-kora-warning/30 bg-kora-warning/10 p-2.5 text-xs text-kora-warning space-y-1">
                {call.failoverEvents.map((evt, i) => (
                  <p key={i} className="flex items-center gap-1.5">
                    <RefreshCw className="size-3 shrink-0" aria-hidden />
                    Simulated {evt.channel.toUpperCase()} failover: {evt.from} → {evt.to}
                  </p>
                ))}
              </div>
            )}

            {call.toolCalls.length > 0 && (
              <div className="w-full max-h-32 overflow-y-auto rounded-md border border-border bg-muted/30 p-2 text-[11px] space-y-1.5">
                <div className="flex items-center gap-1 font-medium text-muted-foreground">
                  <Wrench className="size-3" aria-hidden />
                  Live Tool Calls ({call.toolCalls.length})
                </div>
                {call.toolCalls.map((tc, i) => (
                  <div key={i} className="rounded border border-border/70 bg-background px-2 py-1 space-y-0.5">
                    <div className="font-mono font-medium text-foreground">{tc.name}</div>
                    <pre className="overflow-x-auto text-[10px] text-muted-foreground">
                      {JSON.stringify(tc.arguments)}
                    </pre>
                  </div>
                ))}
              </div>
            )}

            {call.transcripts.length > 0 && (
              <div className="w-full max-h-40 overflow-y-auto rounded-md border border-border bg-background/60 p-2 text-xs space-y-1">
                {call.transcripts.map((entry, i) => (
                  <p key={i}>
                    <span className="font-medium">{entry.role === "caller" ? "You" : "Agent"}:</span>{" "}
                    {entry.text}
                  </p>
                ))}
              </div>
            )}

            {onPlayPreview && (
              <div className="w-full border-t border-border pt-4 flex flex-col items-center gap-3">
                <p className="text-xs text-muted-foreground flex items-center gap-1">
                  <Mic className="size-3" aria-hidden />
                  Or just hear one line in this voice, no mic needed
                </p>
                <button
                  type="button"
                  onClick={onPlayPreview}
                  disabled={previewState === "loading"}
                  className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium hover:bg-muted transition-colors disabled:opacity-50"
                >
                  {previewState === "loading" ? (
                    <Loader2 className="size-4 animate-spin" aria-hidden />
                  ) : (
                    <Play className="size-4" aria-hidden />
                  )}
                  Hear this agent
                </button>
                {previewState === "error" && (
                  <p className="text-xs text-destructive text-center">Preview failed — try a different voice, or try again in a minute.</p>
                )}
                {previewUrl && (
                  <audio
                    controls
                    autoPlay
                    src={previewUrl}
                    className="h-9 w-full"
                    aria-label="Voice preview playback"
                  >
                    <track kind="captions" />
                  </audio>
                )}
              </div>
            )}

            {testCallPhoneFetchFn && (
              <div className="w-full border-t border-border pt-4 flex flex-col items-center gap-3">
                <p className="text-xs text-muted-foreground flex items-center gap-1">
                  <PhoneCall className="size-3" aria-hidden />
                  Or get a real call on your phone — actual telephony cost applies
                </p>
                <div className="flex w-full gap-2">
                  <input
                    type="tel"
                    value={phoneNumber}
                    onChange={(e) => setPhoneNumber(e.target.value)}
                    placeholder="+15551234567"
                    disabled={phoneCallState === "loading"}
                    className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-sm disabled:opacity-50"
                  />
                  <button
                    type="button"
                    onClick={startPhoneCallback}
                    disabled={phoneCallState === "loading" || !phoneNumber.trim()}
                    className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium hover:bg-muted transition-colors disabled:opacity-50 whitespace-nowrap"
                  >
                    {phoneCallState === "loading" ? (
                      <Loader2 className="size-4 animate-spin" aria-hidden />
                    ) : (
                      <PhoneCall className="size-4" aria-hidden />
                    )}
                    Call me
                  </button>
                </div>
                {phoneCallState === "sent" && (
                  <p className="text-xs text-success text-center">Calling now — pick up in a few seconds.</p>
                )}
                {phoneCallState === "error" && (
                  <p className="text-xs text-destructive text-center">{phoneCallError}</p>
                )}
              </div>
            )}
          </TabsContent>

          <TabsContent value="text" className="flex-1 flex flex-col pt-4">
            <AgentTestChat fetchFn={chatFetchFn} templateName={templateName} />
          </TabsContent>

          {compiledPromptFetchFn && (
            <TabsContent value="prompt" className="flex-1 flex flex-col pt-4 overflow-hidden">
              <CompiledPromptPanel fetchFn={compiledPromptFetchFn} configKey={configKey ?? ""} />
            </TabsContent>
          )}
        </Tabs>
      </SheetContent>
    </Sheet>
  );
}

