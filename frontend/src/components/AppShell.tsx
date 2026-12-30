import { useState, type ReactNode } from "react";
import { testerMode } from "@/lib/accounts";
import { Navigate, NavLink, useLocation } from "react-router-dom";
import {
  LayoutDashboard, Menu, X, Languages, Mic, Store, ListChecks, Files, FolderUp, GitCompare,
  FileCheck2, MessagesSquare, ClipboardCheck, BookOpen, ChartColumn, ShieldCheck,
  ChevronDown, RefreshCw, Headphones
} from "lucide-react";
import { CaseContextBar } from "@/components/CaseContextBar";
import { useAppState } from "@/context/AppStateContext";
import { NAV_ITEMS } from "@/lib/navigation";

const groups = [
  { title: "Your business", items: [
    ["/dashboard", "My assessments", LayoutDashboard],
    ["/workspace", "AI assistant", Mic], ["/facts", "Business details", Store],
    ["/pathway", "Requirements", ListChecks],
  ] },
  { title: "Documents & review", items: [
    ["/checklist", "Document checklist", Files], ["/documents", "Upload documents", FolderUp],
    ["/delta", "Changes", GitCompare], ["/readiness", "Readiness report", FileCheck2],
    ["/escalation", "Request review", MessagesSquare],
  ] },
  { title: "Staff tools", items: [
    ["/reviewer", "Reviewer workspace", ClipboardCheck], ["/sources", "Source library", BookOpen],
    ["/evaluation", "Evaluation", ChartColumn], ["/admin/voice-research", "Voice research", Headphones],
  ] },
] as const;

export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { selectedLanguage, languages, backendError, refreshBackendState, authToken, staffRole } = useAppState();
  const language = languages.find((l) => l.code === selectedLanguage);
  const page = NAV_ITEMS.find((item) => item.path === pathname);
  const volunteer = pathname.startsWith("/research/voice");
  const workspace = pathname === "/workspace";
  const staff = groups[2].items.some(([path]) => path === pathname);

  const dashboard = pathname === "/dashboard";
  if (dashboard && staffRole) return <Navigate to="/reviewer" replace/>;
  if (dashboard && !authToken) return <Navigate to="/login" replace/>;
  if (!testerMode && !authToken && !volunteer && !workspace && pathname !== "/language")
    return <Navigate to="/login" replace/>;

  return (
    <div className="rr-shell" onKeyDown={(e) => {
      if (e.key === "Escape" && open) {
        setOpen(false);
        document.getElementById("menu-toggle")?.focus();
      }
    }}>
      <a href="#main-workspace" className="sr-only focus:not-sr-only">Skip to main workspace</a>
      <header className="rr-header">
        <div>
          {!volunteer && <button type="button" className="rr-menu" id="menu-toggle"
            aria-controls="workspace-nav" aria-expanded={open}
            aria-label={open ? "Close navigation menu" : "Open navigation menu"}
            onClick={() => setOpen(!open)}>{open ? <X /> : <Menu />}</button>}
          <NavLink to="/" className="rr-brand" onClick={() => setOpen(false)}>
            <img alt="" width="38" height="38" src="/mark.svg" />
            <span>RegReady <b>AI</b></span>
          </NavLink>
          <span className="rr-notice"><ShieldCheck size={16}/>Synthetic prototype only</span>
          {!volunteer && <NavLink to="/language" className="rr-lang" onClick={() => setOpen(false)}>
            <Languages size={18}/><span>Language: {language?.display_name || selectedLanguage}</span>
          </NavLink>}
        </div>
      </header>
      <div className="rr-layout">
        {!volunteer && <aside id="workspace-nav" className={open ? "is-open" : ""}>
          <nav aria-label="Primary workspace navigation">
            {groups.map(({title, items}) => {
              if (!testerMode && (title === "Staff tools") !== !!staffRole) return null;
              const links = items.map(([path, label, Icon]) =>
                path === "/admin/voice-research" && staffRole === "reviewer" ? null : (
                <NavLink key={path} to={path} onClick={() => setOpen(false)}>
                  <Icon aria-hidden="true" size={19}/>{label}
                </NavLink>
              ));
              return title === "Staff tools" ? (
                <details key={title} open={staff}>
                  <summary>{title}<ChevronDown size={16}/></summary>{links}
                </details>
              ) : <section key={title}><h2>{title}</h2>{links}</section>;
            })}
          </nav>
        </aside>}
        <main id="main-workspace" tabIndex={-1}>
          <div className="mx-auto max-w-[960px] space-y-5">
            {!workspace && page && <h1 className="text-2xl font-bold tracking-tight">{page.label}</h1>}
            {backendError && <div className="rr-error" role="alert">
              Connection unavailable. Your changes may not be saved.
              <button onClick={() => void refreshBackendState()}><RefreshCw size={15}/>Retry</button>
            </div>}
            {!volunteer && !dashboard && (!workspace || authToken) && <CaseContextBar />}
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
