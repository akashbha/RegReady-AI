import React, { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { Menu, RefreshCw, ShieldAlert, X } from "lucide-react";
import { CaseContextBar } from "@/components/CaseContextBar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAppState } from "@/context/AppStateContext";
import { NAV_ITEMS, type NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";

const GROUPS: NavItem["group"][] = [
  "Intake & facts",
  "Pathway & evidence",
  "Outputs & escalation",
  "Operations & audit",
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const location = useLocation();
  const {
    selectedLanguage,
    languages,
    servicesHealth,
    backendReachable,
    backendError,
    refreshBackendState,
  } = useAppState();

  const currentNav = NAV_ITEMS.find((item) => item.path === location.pathname) || NAV_ITEMS[1];
  const activeLang = languages.find((l) => l.code === selectedLanguage);
  const unconfiguredCount =
    servicesHealth?.services.filter((s) => s.status === "unconfigured").length ?? 0;

  const renderNavLinks = (onNavigate?: () => void) => (
    <nav aria-label="Primary workspace navigation" className="space-y-5">
      {GROUPS.map((group) => {
        const items = NAV_ITEMS.filter((item) => item.group === group);
        return (
          <div key={group}>
            <p className="px-3 text-xs font-semibold text-ink-muted">{group}</p>
            <ul className="mt-1.5 space-y-1">
              {items.map((item) => (
                <li key={item.path}>
                  <NavLink
                    to={item.path}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        "flex min-h-[40px] items-center justify-between rounded-md px-3 py-2 text-sm font-medium transition-colors",
                        isActive
                          ? "bg-forest text-white"
                          : "text-ink hover:bg-forest-soft/70",
                      )
                    }
                  >
                    <span>{item.label}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-ivory text-ink">
      <a
        href="#main-workspace"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-forest focus:px-4 focus:py-2 focus:text-white"
      >
        Skip to main workspace
      </a>

      {/* Top governance & system state strip */}
      <header className="relative z-30 border-b border-hairline bg-paper lg:sticky lg:top-0">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-3 px-4 py-3 lg:px-6">
          <div className="flex items-center gap-3">
            <Button
              variant="outline"
              size="sm"
              className="lg:hidden"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-expanded={mobileMenuOpen}
              aria-label={mobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
            >
              {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
              <span>Menu</span>
            </Button>

            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-md bg-forest text-sm font-bold text-white">
                RR
              </div>
              <div>
                <p className="text-sm font-bold leading-tight text-ink">RegReady AI</p>
                <p className="text-xs text-ink-muted">MSME Government Interface Navigator</p>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="warning" className="gap-1.5">
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Synthetic prototype only</span>
            </Badge>

            <NavLink to="/language">
              <Badge variant="neutral" className="cursor-pointer hover:bg-forest-soft">
                Language: {activeLang ? activeLang.display_name : selectedLanguage}
              </Badge>
            </NavLink>

            {backendReachable ? (
              <Badge variant={unconfiguredCount > 0 ? "warning" : "satisfied"}>
                {unconfiguredCount > 0
                  ? `${unconfiguredCount} external services unconfigured`
                  : "Backend services configured"}
              </Badge>
            ) : (
              <Badge variant="danger">Backend offline</Badge>
            )}

            <Button
              variant="ghost"
              size="sm"
              onClick={() => void refreshBackendState()}
              aria-label="Refresh backend service status"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Refresh state</span>
            </Button>
          </div>
        </div>
      </header>

      {/* Mobile collapsible navigation drawer */}
      {mobileMenuOpen && (
        <div className="border-b border-hairline bg-sage px-4 py-4 lg:hidden">
          {renderNavLinks(() => setMobileMenuOpen(false))}
        </div>
      )}

      <div className="mx-auto flex max-w-[1360px]">
        {/* Desktop left navigation rail */}
        <aside className="hidden w-[264px] shrink-0 border-r border-hairline bg-sage px-3 py-6 lg:block">
          {renderNavLinks()}
        </aside>

        {/* Main workspace canvas */}
        <main id="main-workspace" className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-10 lg:py-8">
          <div className="mx-auto max-w-[920px] space-y-6">
            <div className="border-b border-hairline pb-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h1 className="text-2xl font-bold tracking-tight text-ink">{currentNav.label}</h1>
                <Badge variant="neutral">{currentNav.phaseStatus}</Badge>
              </div>
              <p className="mt-1.5 max-w-[70ch] text-sm text-ink-muted">{currentNav.summary}</p>
            </div>

            {!backendReachable && (
              <div
                role="alert"
                className="rounded-lg border border-[#EABABA] bg-[#FCEEEE] px-4 py-3 text-sm text-[#7D1D1D]"
              >
                FastAPI backend is not reachable ({backendError || "connection refused"}). Start the
                backend server on port 8000 to inspect live service health and manifest data.
              </div>
            )}

            <CaseContextBar />

            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
