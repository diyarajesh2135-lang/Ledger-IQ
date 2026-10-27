import { Route, Switch, Redirect } from "wouter";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import ErrorBoundary from "@/components/ErrorBoundary";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { AuthProvider, useAuth } from "@/contexts/AuthContext";
import { LoadingScreen } from "@/components/FoundationStates";
import AuthPage from "@/pages/AuthPage";
import RegisterPage from "@/pages/RegisterPage";
import DatasetsPage from "@/pages/DatasetsPage";
import DatasetDetailPage from "@/pages/DatasetDetailPage";
import AnalysisPage from "@/pages/AnalysisPage";
import CopilotPage from "@/pages/CopilotPage";
import InvoicesPage from "@/pages/InvoicesPage";
import AuditPage from "@/pages/AuditPage";
import ReportsPage from "@/pages/ReportsPage";
import SecurityPage from "@/pages/SecurityPage";
import { FoundationRoute, WorkspacePage } from "@/pages/WorkspacePage";

function ProtectedRoutes() {
  const { status } = useAuth();
  if (status === "loading") return <LoadingScreen />;
  if (status === "unauthenticated") return <Switch><Route path="/register" component={RegisterPage} /><Route component={AuthPage} /></Switch>;
  return <Switch>
    <Route path="/" component={WorkspacePage} />
    <Route path="/datasets" component={DatasetsPage} />
    <Route path="/datasets/:datasetId/analysis" component={AnalysisPage} />
    <Route path="/datasets/:datasetId" component={DatasetDetailPage} />
    <Route path="/analysis"><Redirect to="/datasets" /></Route>
    <Route path="/knowledge"><Redirect to="/copilot" /></Route>
    <Route path="/copilot" component={CopilotPage} />
    <Route path="/invoices" component={InvoicesPage} />
    <Route path="/audit" component={AuditPage} />
    <Route path="/reports" component={ReportsPage} />
    <Route path="/security" component={SecurityPage} />
    <Route path="/404"><FoundationRoute title="Not found" eyebrow="Workspace" description="The requested workspace route does not exist." /></Route>
    <Route><Redirect to="/404" /></Route>
  </Switch>;
}

export default function App() {
  return <ErrorBoundary><ThemeProvider defaultTheme="light"><AuthProvider><TooltipProvider><Toaster /><ProtectedRoutes /></TooltipProvider></AuthProvider></ThemeProvider></ErrorBoundary>;
}
