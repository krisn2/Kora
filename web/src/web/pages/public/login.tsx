import { useState } from "react";
import { useLocation } from "wouter";
import { Loader as Loader2, ShieldCheck, Sparkles, Zap } from "lucide-react";
import { apiFetch } from "../../lib/api";
import { setAuthTokens } from "../../lib/user-session";
import { appPath } from "../../lib/route-base";
import { useTheme } from "../../lib/theme";
import { cn } from "../../lib/utils";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";

const VALUE_PROPS = [
  { icon: Zap, text: "Low-latency Pipecat voice pipeline with real-time barge-in and mock dev mode." },
  { icon: ShieldCheck, text: "DNC enforcement, calling windows, and provenance checks on every call." },
  { icon: Sparkles, text: "Built for company & agency intake, scheduling, and follow-up workflows." },
];

export function LoginPage({ initialMode = "signin" }: { initialMode?: "signin" | "signup" }) {
  const { theme } = useTheme();
  const [, setLocation] = useLocation();
  const [mode, setMode] = useState<"signin" | "signup">(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const endpoint = mode === "signin" ? "/api/auth/login" : "/api/auth/register";
      const body =
        mode === "signin"
          ? { email, password }
          : {
              email,
              password,
              full_name: fullName.trim() || undefined,
              org_name: orgName.trim() || undefined,
            };
      const res = await apiFetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = (await res.json().catch(() => ({}))) as {
        access_token?: string;
        refresh_token?: string;
        detail?: string;
      };
      if (!res.ok || !data.access_token || !data.refresh_token) {
        setError(data.detail ?? `Authentication failed (${res.status})`);
        return;
      }
      setAuthTokens(data.access_token, data.refresh_token);
      setLocation(appPath("/"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Network error");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div
      className={cn(
        "theme-kora min-h-screen bg-background text-foreground font-sans",
        theme === "dark" && "dark",
      )}
    >
      <div className="grid min-h-screen lg:grid-cols-2">
        <div className="relative hidden overflow-hidden bg-[linear-gradient(160deg,color-mix(in_oklch,var(--primary)_18%,var(--background)),var(--background)_65%)] lg:flex lg:flex-col lg:justify-between lg:p-12">
          <div className="flex items-center gap-2.5">
            <div className="flex size-9 items-center justify-center rounded-lg bg-primary shadow-sm">
              <span className="font-display text-base font-bold text-primary-foreground select-none">
                W
              </span>
            </div>
            <span className="font-display text-lg font-semibold tracking-tight">kora</span>
          </div>

          <div className="max-w-sm">
            <h2 className="font-display text-3xl font-semibold leading-tight tracking-tight">
              AI voice agents for every inbound and outbound call.
            </h2>
            <ul className="mt-8 flex flex-col gap-5">
              {VALUE_PROPS.map(({ icon: Icon, text }) => (
                <li key={text} className="flex items-start gap-3">
                  <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                    <Icon className="size-4" aria-hidden />
                  </span>
                  <span className="text-sm leading-relaxed text-muted-foreground">{text}</span>
                </li>
              ))}
            </ul>
          </div>

          <p className="text-xs text-muted-foreground">
            Standalone Company &amp; Agency Voice Platform
          </p>
        </div>

        <div className="flex min-h-screen items-center justify-center px-6 py-12">
          <div className="w-full max-w-sm space-y-6">
            <div>
              <h1 className="font-display text-2xl font-semibold tracking-tight">
                {mode === "signin" ? "Sign in to your workspace" : "Create your agency workspace"}
              </h1>
              <p className="mt-1 text-sm text-muted-foreground">
                {mode === "signin"
                  ? "Use your email and password to access your voice agents."
                  : "Register an organization to configure agents, leads, and workflows."}
              </p>
            </div>

            <Tabs value={mode} onValueChange={(v) => setMode(v as "signin" | "signup")}>
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="signin">Sign in</TabsTrigger>
                <TabsTrigger value="signup">Register</TabsTrigger>
              </TabsList>

              <TabsContent value="signin" />
              <TabsContent value="signup" />
            </Tabs>

            <form onSubmit={handleSubmit} className="space-y-4">
              {mode === "signup" && (
                <>
                  <div className="space-y-1.5">
                    <Label htmlFor="org_name">Organization / Company Name</Label>
                    <Input
                      id="org_name"
                      value={orgName}
                      onChange={(e) => setOrgName(e.target.value)}
                      placeholder="Acme Agency"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="full_name">Your Name</Label>
                    <Input
                      id="full_name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="Alex Taylor"
                    />
                  </div>
                </>
              )}

              <div className="space-y-1.5">
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="password">Password</Label>
                <Input
                  id="password"
                  type="password"
                  required
                  minLength={mode === "signup" ? 8 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                />
              </div>

              {error && (
                <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  {error}
                </p>
              )}

              <Button type="submit" className="w-full" disabled={loading}>
                {loading && <Loader2 className="size-4 animate-spin mr-2" />}
                {mode === "signin" ? "Sign in" : "Create workspace"}
              </Button>

              {mode === "signin" && (
                <div className="rounded-lg border border-border bg-muted/40 p-3 text-xs space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-foreground">Default demo account</span>
                    <button
                      type="button"
                      onClick={() => {
                        setEmail("demo@kora.local");
                        setPassword("DemoPass123!");
                        setError(null);
                      }}
                      className="text-primary font-medium hover:underline"
                    >
                      Fill credentials
                    </button>
                  </div>
                  <div className="font-mono text-[11px] text-muted-foreground space-y-0.5">
                    <div>Email: demo@kora.local</div>
                    <div>Password: DemoPass123!</div>
                  </div>
                </div>
              )}
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}

