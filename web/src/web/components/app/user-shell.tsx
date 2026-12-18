import { createContext, useContext, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "wouter";
import {
  LayoutDashboard,
  Bot,
  Phone,
  Users,
  BookOpen,
  GitBranch,
  Hash,
  Webhook,
  Gauge,
  Settings,
  LogOut,
} from "lucide-react";
import { useTheme } from "../../lib/theme";
import { cn } from "../../lib/utils";
import { appPath } from "../../lib/route-base";
import {
  appFetch,
  getAccessToken,
  getRefreshToken,
  isSigningOut,
  onAuthChange,
  signOutToLogin,
} from "../../lib/user-session";
import { getVertical, type VerticalDefinition } from "../../lib/verticals";
import { AppShell, type NavItem } from "../shell/app-shell";
import { Button } from "../ui/button";

export type UserMe = {
  user: { id: string; email: string | null } | null;
  role: string | null;
  needsOnboarding: boolean;
  org: {
    id: string;
    name: string | null;
    status: "active" | "suspended" | "closed";
    vertical: string;
    plan_name: string | null;
    currency: string | null;
    country_code: string | null;
    timezone: string | null;
    contact_email: string | null;
    webhook_url: string | null;
    human_transfer_number: string | null;
    calling_window_test_mode_until: string | null;
    telephony_provider: string | null;
  };
};

export type UserContextValue = {
  me: UserMe;
  vertical: VerticalDefinition;
  flags: Record<string, boolean>;
  isFlagEnabled: (key: string) => boolean;
};

export const UserContext = createContext<UserContextValue | null>(null);

export function useUser() {
  const ctx = useContext(UserContext);
  if (!ctx) throw new Error("useUser must be used inside UserShell");
  return ctx;
}

function Notice({ title, body, action }: { title: string; body: string; action?: React.ReactNode }) {
  const { theme } = useTheme();
  return (
    <div
      className={cn(
        "theme-kora shell-spacious min-h-screen flex flex-col items-center justify-center px-6",
        "bg-background text-foreground font-sans",
        theme === "dark" && "dark",
      )}
      role="status"
      aria-live="polite"
    >
      <div className="mb-8 flex size-10 items-center justify-center rounded-xl bg-primary shadow-sm">
        <span className="font-display text-base font-bold text-primary-foreground select-none">W</span>
      </div>
      <div className="max-w-md text-center">
        <h1 className="font-display text-xl font-semibold">{title}</h1>
        <p className="mt-2 text-sm text-muted-foreground leading-relaxed">{body}</p>
        {action && <div className="mt-5 flex justify-center">{action}</div>}
      </div>
    </div>
  );
}

const APP_NAV: NavItem[] = [
  { href: appPath("/"), label: "Dashboard", icon: LayoutDashboard },
  { href: appPath("/agents"), label: "Agents", icon: Bot, match: /^\/app\/agents/ },
  { href: appPath("/calls"), label: "Calls", icon: Phone, match: /^\/app\/calls/ },
  { href: appPath("/leads"), label: "Leads", icon: Users, match: /^\/app\/leads/ },
  { href: appPath("/knowledge-base"), label: "Knowledge Base", icon: BookOpen },
  { href: appPath("/workflows"), label: "Workflows", icon: GitBranch, match: /^\/app\/workflows/ },
  { href: appPath("/numbers"), label: "Phone Numbers", icon: Hash },
  { href: appPath("/integrations"), label: "Webhooks & CRM", icon: Webhook },
  { href: appPath("/usage"), label: "Usage & Quotas", icon: Gauge },
  { href: appPath("/settings"), label: "Settings", icon: Settings },
];

export function UserShell({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [, setLocation] = useLocation();
  const [hasSession, setHasSession] = useState(() => Boolean(getAccessToken() || getRefreshToken()));

  useEffect(() => {
    const update = () => {
      const ok = Boolean(getAccessToken() || getRefreshToken());
      setHasSession(ok);
      if (!ok) {
        queryClient.clear();
        setLocation("/login");
      }
    };
    return onAuthChange(update);
  }, [queryClient, setLocation]);

  useEffect(() => {
    if (!hasSession) {
      setLocation("/login");
    }
  }, [hasSession, setLocation]);

  const meQuery = useQuery({
    queryKey: ["app-me"],
    enabled: hasSession,
    queryFn: async () => {
      const res = await appFetch("/api/app/me");
      if (!res.ok) throw new Error(`me failed (${res.status})`);
      return (await res.json()) as UserMe;
    },
    retry: false,
  });

  if (!hasSession || isSigningOut()) {
    return <Notice title="Redirecting to sign in" body="Opening your authentication screen..." />;
  }

  if (meQuery.isLoading) {
    return <Notice title="Loading workspace" body="Fetching your organization settings and agents..." />;
  }

  if (meQuery.isError || !meQuery.data) {
    return (
      <Notice
        title="Couldn't load workspace"
        body={meQuery.error instanceof Error ? meQuery.error.message : "Session expired or API unreachable."}
        action={
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => meQuery.refetch()}>
              Retry
            </Button>
            <Button onClick={() => void signOutToLogin()}>Sign out</Button>
          </div>
        }
      />
    );
  }

  const me = meQuery.data;
  const vertical = getVertical(me.org.vertical);

  return (
    <UserContext.Provider value={{ me, vertical, flags: {}, isFlagEnabled: () => true }}>
      <AppShell
        density="spacious"
        nav={APP_NAV}
        brand={
          <div className="flex items-center gap-2.5 px-1">
            <div className="flex size-8 items-center justify-center rounded-lg bg-primary shadow-sm">
              <span className="font-display text-sm font-bold text-primary-foreground select-none">W</span>
            </div>
            <div className="min-w-0">
              <div className="truncate font-display text-sm font-semibold">{me.org.name || "Agency Workspace"}</div>
              <div className="truncate text-[11px] text-muted-foreground">{me.user?.email}</div>
            </div>
          </div>
        }
        footer={
          <Button
            variant="ghost"
            size="sm"
            className="w-full justify-start gap-2 text-muted-foreground hover:text-foreground"
            onClick={() => void signOutToLogin()}
          >
            <LogOut className="size-4" />
            Sign out
          </Button>
        }
      >
        {children}
      </AppShell>
    </UserContext.Provider>
  );
}

