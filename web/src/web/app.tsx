import { useState } from "react";
import { Redirect, Route, Switch } from "wouter";
import { appPath } from "./lib/route-base";
import { getAccessToken, getRefreshToken } from "./lib/user-session";
import { ErrorBoundary } from "./components/error-boundary";
import { ChunkErrorBoundary } from "./components/chunk-error-boundary";
import { UserShell } from "./components/app/user-shell";
import { LoginPage } from "./pages/public/login";
import { UserHomePage } from "./pages/app/home";
import { UserAgentsPage } from "./pages/app/agents";
import { UserCallsPage } from "./pages/app/calls";
import { UserCallDetailPage } from "./pages/app/call-detail";
import { UserLeadsPage } from "./pages/app/leads";
import { UserKnowledgeBasePage } from "./pages/app/knowledge-base";
import { UserWorkflowsPage } from "./pages/app/workflows";
import { UserNumbersPage } from "./pages/app/numbers";
import { UserIntegrationsPage } from "./pages/app/integrations";
import { UserUsagePage } from "./pages/app/usage";
import { UserSettingsPage } from "./pages/app/settings";

function UserAppRoutes() {
  return (
    <UserShell>
      <Switch>
        <Route path={appPath("/")} component={UserHomePage} />
        <Route path={appPath("/agents")} component={UserAgentsPage} />
        <Route path={appPath("/agents/:agentKey")} component={UserAgentsPage} />
        <Route path={appPath("/calls")} component={UserCallsPage} />
        <Route path={appPath("/calls/:id")} component={UserCallDetailPage} />
        <Route path={appPath("/leads")} component={UserLeadsPage} />
        <Route path={appPath("/knowledge-base")} component={UserKnowledgeBasePage} />
        <Route path={appPath("/workflows")} component={UserWorkflowsPage} />
        <Route path={appPath("/workflows/:id")} component={UserWorkflowsPage} />
        <Route path={appPath("/numbers")} component={UserNumbersPage} />
        <Route path={appPath("/integrations")} component={UserIntegrationsPage} />
        <Route path={appPath("/usage")} component={UserUsagePage} />
        <Route path={appPath("/settings")} component={UserSettingsPage} />
        <Route>
          <Redirect to={appPath("/")} />
        </Route>
      </Switch>
    </UserShell>
  );
}

function RootRedirect() {
  const [hasSession] = useState(() => Boolean(getAccessToken() || getRefreshToken()));
  return <Redirect to={hasSession ? appPath("/") : "/login"} />;
}

export default function App() {
  return (
    <ErrorBoundary>
      <ChunkErrorBoundary>
        <Switch>
          <Route path="/login">{() => <LoginPage initialMode="signin" />}</Route>
          <Route path="/register">{() => <LoginPage initialMode="signup" />}</Route>
          <Route path="/">{() => <RootRedirect />}</Route>
          <Route path={`${appPath("/")}/*?`} component={UserAppRoutes} />
          <Route>{() => <RootRedirect />}</Route>
        </Switch>
      </ChunkErrorBoundary>
    </ErrorBoundary>
  );
}
