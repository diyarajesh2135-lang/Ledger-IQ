import { Redirect, Route, Switch } from "wouter";
import { AuthProvider, useAuth } from "@/lib/auth";
import { AssistantProvider } from "@/lib/assistant";
import { Shell } from "@/components/Shell";
import { Spinner, ToastProvider } from "@/components/ui";
import { Register, SignIn } from "@/pages/Auth";
import Overview from "@/pages/Overview";
import Audits from "@/pages/Audits";
import WorkspacePage from "@/pages/Workspace";
import ImportWizard from "@/pages/ImportWizard";
import Transactions from "@/pages/Transactions";
import { ReportDetail, Reports } from "@/pages/Reports";
import Policies from "@/pages/Policies";
import Settings from "@/pages/Settings";
import Landing from "@/pages/Landing";
import { GstDetail, GstList } from "@/pages/Gst";

function Routes() {
  const { status } = useAuth();
  if (status === "loading") return <Spinner />;
  if (status === "out") {
    return (
      <Switch>
        <Route path="/" component={Landing} />
        <Route path="/signin" component={SignIn} />
        <Route path="/register" component={Register} />
        <Route path="/home"><Redirect to="/" /></Route>
        <Route component={SignIn} />
      </Switch>
    );
  }
  return (
    <Switch>
      <Route path="/home" component={Landing} />
      <Route>
    <AssistantProvider>
      <Shell>
        <Switch>
          <Route path="/" component={Overview} />
          <Route path="/audits" component={Audits} />
          <Route path="/audits/:id/import" component={ImportWizard} />
          <Route path="/audits/:id" component={WorkspacePage} />
          <Route path="/transactions" component={Transactions} />
          <Route path="/gst" component={GstList} />
          <Route path="/gst/:id" component={GstDetail} />
          <Route path="/reports" component={Reports} />
          <Route path="/reports/:id" component={ReportDetail} />
          <Route path="/policies" component={Policies} />
          <Route path="/settings" component={Settings} />
          {/* earlier routes */}
          <Route path="/datasets/:rest*"><Redirect to="/audits" /></Route>
          <Route path="/security"><Redirect to="/settings?tab=security" /></Route>
          <Route path="/invoices"><Redirect to="/audits" /></Route>
          <Route path="/register"><Redirect to="/" /></Route>
          <Route path="/signin"><Redirect to="/" /></Route>
          <Route><div className="py-24 text-center text-[13px] text-muted">Page not found.</div></Route>
        </Switch>
      </Shell>
    </AssistantProvider>
      </Route>
    </Switch>
  );
}

export default function App() {
  return <ToastProvider><AuthProvider><Routes /></AuthProvider></ToastProvider>;
}
