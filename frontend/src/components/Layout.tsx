import { useLanguage } from "./Language";
import { Boxes, ChartNoAxesColumnIncreasing, House, LogOut, Menu, Package, PanelLeftClose, PanelLeftOpen, Search, Settings2, Sparkles, UsersRound } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Coordinator } from "../types/auth";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { ThemeButton } from "./Theme";
import DatabaseBadge from "./DatabaseBadge";
import { displayOrderReference, validOrderContext, withOrder } from "../api/orderContext";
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
  const { t } = useLanguage();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const profile = useRef<HTMLDetailsElement>(null);
  const profileTrigger = useRef<HTMLElement>(null);
  const activeSection = new URLSearchParams(location.search).get("section");
  useEffect(() => {
    setMenuOpen(false);
    setSearchOpen(false);
    setSearch("");
    if (profile.current) profile.current.open = false;
  }, [location.key]);
  useEffect(() => {
    if (menuOpen) document.querySelector<HTMLAnchorElement>("#main-navigation a")?.focus();
  }, [menuOpen]);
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
  const query = search.trim().toLowerCase();
  const sections = [...tabs.map(item => ({ label: item.label, path: item.to })),
    ...(isLive ? management.map(item => ({ label: item.label, path: `/setup?section=${item.section}` })) : []),
    { label: "Settings", path: "/settings" }, { label: "Notifications", path: "/notifications" }];
  const matches = query ? [...sections,
    ...(dashboard.data?.activeOrders.map(order => ({
      label: `${displayOrderReference(order.id)} · ${order.customer}`, path: `/orders/${encodeURIComponent(order.id)}`,
    })) ?? [])].filter(item => item.label.toLowerCase().includes(query)).slice(0, 8) : [];
  return <div className={`shell premium-shell${collapsed ? " premium-shell--collapsed" : ""}${menuOpen ? " premium-shell--menu-open" : ""}`}
    onKeyDown={event => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (profile.current?.open) { profile.current.open = false; profileTrigger.current?.focus(); }
      if (menuOpen) { setMenuOpen(false); menuButton.current?.focus(); }
    }}>
    <a className="skip-link" href="#main-content" onClick={event => {
      event.preventDefault();
      document.getElementById("main-content")?.focus();
    }}>Skip to content</a>
    <aside className="premium-sidebar">
      <div className="sidebar-brand"><Brand />
        <button type="button" className="icon-button sidebar-collapse" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed} aria-controls="main-navigation"
          onClick={() => setCollapsed(value => !value)}>
          {collapsed ? <PanelLeftOpen size={19} aria-hidden="true" /> : <PanelLeftClose size={19} aria-hidden="true" />}
        </button>
      </div>
      <nav id="main-navigation" className="sidebar-links" aria-label="Main navigation">
        {tabs.map(({ to, label, icon: Icon }) =>
          <NavLink end={to === "/"} key={to} to={["/work", "/earnings", "/yukti-ai"].includes(to) ? withOrder(to, context) : to} title={t(label)}>
            <Icon size={19} aria-hidden="true" /><span>{t(label)}</span>
          </NavLink>)}
        {isLive && <div className="sidebar-section">
          {management.map(({ section, label, icon: Icon }) => <Link key={section} title={t(label)} to={`/setup?section=${section}`}
            aria-current={location.pathname === "/setup" && activeSection === section ? "page" : undefined}>
            <Icon size={19} aria-hidden="true" /><span>{t(label)}</span>
          </Link>)}
        </div>}
        <div className="sidebar-section"><NavLink to="/settings" title={t("Settings")}><Settings2 size={19} aria-hidden="true" /><span>Settings</span></NavLink></div>
      </nav>
    </aside>
    <header className="premium-header">
      <div className="premium-mobile">
        <button ref={menuButton} type="button" className="icon-button" aria-label={t("Menu")} aria-controls="main-navigation"
          aria-expanded={menuOpen} onClick={() => setMenuOpen(open => !open)}><Menu size={20} aria-hidden="true" /></button>
        <Brand />
      </div>
      <div className="workspace-search" onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setSearchOpen(false);
      }} onKeyDown={event => { if (event.key === "Escape") { setSearchOpen(false); event.stopPropagation(); } }}>
        <Search size={18} aria-hidden="true" />
        <input type="search" aria-label={t("Search pages and active orders")} placeholder={t("Search pages and active orders")}
          value={search} onFocus={() => setSearchOpen(true)} onChange={event => { setSearch(event.target.value); setSearchOpen(true); }} />
        {searchOpen && query && <div className="search-results" aria-label="Search results">
          {matches.length ? matches.map(item => <Link key={item.path} to={item.path}>{item.label}</Link>)
            : <p role="status">{t("No matching pages or active orders.")}</p>}
        </div>}
      </div>
      <div className="header-account">
        <ThemeButton />
        <NotificationBell key={location.pathname} {...notifications} seen={seen} onRead={markRead} />
        <details className="coordinator-menu" ref={profile} onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}>
          <summary className="icon-button coordinator-avatar" role="button" aria-label="Coordinator menu" ref={profileTrigger}>
            {coordinator.name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase() || "C"}
          </summary>
          <div className="coordinator-popover"><strong>{coordinator.name}</strong>
            <Link className="button button--outline" to="/settings"><Settings2 size={17} aria-hidden="true" /> {t("Settings")}</Link>
            <button type="button" className="button button--outline" onClick={signOut}><LogOut size={17} aria-hidden="true" /> {t("Sign out")}</button>
          </div>
        </details>
      </div>
    </header>
    <main id="main-content" className="main" tabIndex={-1}>
      <div className="workspace-page" key={location.pathname}>
        <Outlet context={{ ...coordinator, dashboard, notifications } satisfies WorkspaceContext} />
      </div>
    </main>
    <footer className="footer"><span>{t("Synthetic data")}</span>{isLive && <DatabaseBadge />}</footer>
  </div>;
}
