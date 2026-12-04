import { Boxes, ChartNoAxesColumnIncreasing, ChevronDown, House, LogOut, Menu, Package, Settings2, Sparkles, UsersRound } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Coordinator } from "../types/auth";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import DatabaseBadge from "./DatabaseBadge";
import { validOrderContext, withOrder } from "../api/orderContext";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import type { Dashboard } from "../types/orders";
import { groupAlerts, NotificationBell, type NotificationData } from "./Notifications";
import { isLive } from "../api/client";


const tabs = [
  { to: "/", label: "Home", icon: House },
  { to: "/orders", label: "Orders", icon: Package },
  { to: "/work", label: "Work", icon: UsersRound },
  { to: "/yukti-ai", label: "Yukti AI", icon: Sparkles },
  { to: "/earnings", label: "Earnings", icon: ChartNoAxesColumnIncreasing },
];
const management = [
  { section: "members", label: "Members", icon: UsersRound },
  { section: "materials", label: "Materials", icon: Boxes },
  { section: "products", label: "Products and pay", icon: Settings2 },
];

export function Brand() {
  return <Link className="brand" to="/" aria-label="YuktiFlow home">
    <span className="brand-icon">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.45"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 19c-3-2.4-4.4-5-4.4-7.8 0-2.5 1.5-4.9 4.4-7.2 2.9 2.3 4.4 4.7 4.4 7.2 0 2.8-1.4 5.4-4.4 7.8Z" />
        <path d="M8 10.5a13 13 0 0 0-6-2C2.6 15.1 6.2 19 12 19s9.4-3.9 10-10.5a13 13 0 0 0-6 2M7 21h10" />
      </svg>
    </span>
    <span>Yukti<span className="brand-accent">Flow</span></span>
  </Link>;
}

export interface WorkspaceContext extends Coordinator {
  dashboard: { data?: Dashboard; error?: string };
  notifications: NotificationData;
}

export default function Layout({ coordinator, signOut }: { coordinator: Coordinator; signOut: () => void }) {
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const managementMenu = useRef<HTMLDetailsElement>(null);
  const managementSummary = useRef<HTMLElement>(null);
  const activeSection = new URLSearchParams(location.search).get("section");
  useEffect(() => {
    setMenuOpen(false);
    if (managementMenu.current) managementMenu.current.open = false;
  }, [location.key]);
  // Refresh after navigation so alerts reflect changes made on other screens.
  const loadDashboard = useMemo(() => ordersApi.dashboard.bind(ordersApi), [location.key]);
  const dashboard = useQuery(loadDashboard, true);
  const alerts = dashboard.data?.alerts;
  const groups = useMemo(() => groupAlerts(alerts ?? []), [alerts]);
  const notifications = { groups, loaded: Boolean(dashboard.data), error: dashboard.error };
  const seenKey = JSON.stringify(["yuktiflow.notifications", ordersApi.mode, coordinator.group, coordinator.name]);
  const [seen, setSeen] = useState<ReadonlySet<string>>(() => {
    try {
      return new Set<string>(JSON.parse(sessionStorage.getItem(seenKey) ?? "[]"));
    } catch {
      return new Set();
    }
  });
  const markRead = useCallback((versions: string[]) => {
    setSeen((previous) => versions.every((version) => previous.has(version))
      ? previous : new Set([...previous, ...versions]));
  }, []);
  useEffect(() => {
    try { sessionStorage.setItem(seenKey, JSON.stringify([...seen])); } catch { /* Keep read state in memory. */ }
  }, [seenKey, seen]);
  useEffect(() => {
    if (location.pathname === "/notifications") markRead(groups.map((group) => group.version));
  }, [groups, location.pathname, markRead]);
  const context = validOrderContext(location.pathname.split("/")[2]) || validOrderContext(new URLSearchParams(location.search).get("order"));
  return <div className="shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="header" onKeyDown={event => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (managementMenu.current?.open) {
        managementMenu.current.open = false;
        managementSummary.current?.focus();
      } else if (menuOpen) {
        setMenuOpen(false);
        menuButton.current?.focus();
      }
    }}>
      <div className="header-inner">
        <Brand />
        <button ref={menuButton} type="button" className="icon-button top-menu-toggle" aria-controls="main-navigation"
          aria-expanded={menuOpen} onClick={() => setMenuOpen(open => !open)}>
          <Menu size={20} aria-hidden="true" /> Menu
        </button>
        <nav id="main-navigation" className={`nav top-nav${menuOpen ? " top-nav--open" : ""}`} aria-label="Main navigation">
          {tabs.map(({ to, label, icon: Icon }) => (
            <NavLink end={to === "/"} key={to} to={["/work", "/earnings", "/yukti-ai"].includes(to) ? withOrder(to, context) : to}><Icon size={18} aria-hidden="true" /><span>{label}</span></NavLink>
          ))}
          {isLive && <details ref={managementMenu} className="top-management">
            <summary ref={managementSummary} className={location.pathname === "/setup" ? "top-management--active" : undefined}>
              <Settings2 size={18} aria-hidden="true" /> Manage <ChevronDown size={15} aria-hidden="true" />
            </summary>
            <div className="top-management-links">
              {management.map(({ section, label, icon: Icon }) => <Link key={section} to={`/setup?section=${section}`}
                aria-current={location.pathname === "/setup" && activeSection === section ? "page" : undefined}>
                <Icon size={18} aria-hidden="true" /> {label}
              </Link>)}
            </div>
          </details>}
        </nav>
        <div className="header-account">
          <NotificationBell key={location.pathname} {...notifications} seen={seen} onRead={markRead} />
          <button type="button" className="icon-button" aria-label="Sign out" onClick={signOut} title="Sign out"><LogOut size={19} aria-hidden="true" /></button>
        </div>
      </div>
    </header>
    <main id="main-content" className="main" tabIndex={-1}><Outlet context={{ ...coordinator, dashboard, notifications } satisfies WorkspaceContext} /></main>
    <footer className="footer"><span>Synthetic data</span>{isLive && <DatabaseBadge />}</footer>
  </div>;
}
