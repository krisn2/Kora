import { useState, useRef, useEffect } from "react";
import { Send, Loader as Loader2, Bot, User } from "lucide-react";

type Message = {
  role: "user" | "assistant";
  content: string;
};

type TestChatProps = {
  fetchFn: (messages: { role: string; content: string }[]) => Promise<Response>;
  templateName: string;
};

export function AgentTestChat({ fetchFn, templateName }: TestChatProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  async function handleSend() {
    const text = input.trim();
    if (!text || loading) return;
    setInput("");

    const userMsg: Message = { role: "user", content: text };
    const history = [...messages, userMsg];
    setMessages(history);
    setLoading(true);

    try {
      const apiMessages = history.map((m) => ({ role: m.role, content: m.content }));
      const res = await fetchFn(apiMessages);
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Request failed" }));
        setMessages([
          ...history,
          { role: "assistant", content: `Error: ${err.detail ?? err.error ?? res.statusText}` },
        ]);
        return;
      }
      const data = (await res.json()) as { reply?: string; response?: string };
      setMessages([
        ...history,
        { role: "assistant", content: data.reply ?? data.response ?? "(no response)" },
      ]);
    } catch (err) {
      setMessages([...history, { role: "assistant", content: `Network error: ${String(err)}` }]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="card-kora overflow-hidden">
      <div className="px-4 py-3 border-b border-border bg-muted/40 flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Bot className="size-4 text-primary" />
          Test {templateName}
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={() => setMessages([])}
            className="text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            Clear
          </button>
        )}
      </div>

      <div ref={scrollRef} className="h-72 overflow-y-auto p-4 space-y-3">
        {messages.length === 0 && (
          <p className="text-sm text-muted-foreground text-center py-8">
            Type a message to test this agent&apos;s responses without placing a live call.
          </p>
        )}
        {messages.map((msg, i) => (
          <div key={i} className={`flex gap-2 ${msg.role === "user" ? "justify-end" : ""}`}>
            {msg.role === "assistant" && (
              <div className="shrink-0 mt-0.5">
                <Bot className="size-4 text-primary" />
              </div>
            )}
            <div className={`max-w-[80%] ${msg.role === "user" ? "order-first" : ""}`}>
              <div
                className={`rounded-lg px-3 py-2 text-sm leading-relaxed ${
                  msg.role === "user"
                    ? "bg-primary text-primary-foreground"
                    : "bg-muted/60 border border-border"
                }`}
              >
                {msg.content}
              </div>
            </div>
            {msg.role === "user" && (
              <div className="shrink-0 mt-0.5">
                <User className="size-4 text-muted-foreground" />
              </div>
            )}
          </div>
        ))}
        {loading && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" />
            Thinking...
          </div>
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void handleSend();
        }}
        className="border-t border-border p-3 flex gap-2"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Say something as the caller..."
          className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="rounded-md bg-primary px-3 py-2 text-primary-foreground disabled:opacity-50"
          aria-label="Send message"
        >
          <Send className="size-4" />
        </button>
      </form>
    </div>
  );
}

