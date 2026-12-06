import { LanguagePicker, useLanguage } from "./Language";
import { Boxes, ChartNoAxesColumnIncreasing, ChevronDown, Globe2, House, LogOut, Package, Search, Settings2, Sparkles, UsersRound } from "lucide-react";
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
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const more = useRef<HTMLDetailsElement>(null);
  const languageMenu = useRef<HTMLDetailsElement>(null);
  const profile = useRef<HTMLDetailsElement>(null);
  const profileTrigger = useRef<HTMLElement>(null);
  useEffect(() => {
    if (more.current) more.current.open = false;
    if (languageMenu.current) languageMenu.current.open = false;
    setSearchOpen(false);
    setSearch("");
    if (profile.current) profile.current.open = false;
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
  const query = search.trim().toLowerCase();
  const sections = [...tabs.map(item => ({ label: item.label, path: item.to })),
    ...management.map(item => ({ label: item.label, path: `/${item.section}` })),
    { label: "Settings", path: "/settings" }, { label: "Notifications", path: "/notifications" }];
  const matches = query ? [...sections,
    ...(dashboard.data?.activeOrders.map(order => ({
      label: `${displayOrderReference(order.id)} · ${order.customer}`, path: `/orders/${encodeURIComponent(order.id)}`,
    })) ?? [])].filter(item => item.label.toLowerCase().includes(query)).slice(0, 8) : [];
  const closeDisclosure = (event: React.KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Escape") return;
    const open = event.target instanceof Element ? event.target.closest<HTMLDetailsElement>("details[open]") : null;
    if (!open) return;
    open.open = false;
    open.querySelector("summary")?.focus();
    event.stopPropagation();
  };
  return <div className="shell mono-shell" onKeyDown={closeDisclosure}>
    <a className="skip-link" href="#main-content" onClick={event => {
      event.preventDefault();
      document.getElementById("main-content")?.focus();
    }}>{t("Skip to content")}</a>
    <header className="mono-header">
      <Brand />
      <nav className="mono-tabs" aria-label={t("Main navigation")}>
        {tabs.map(({ to, label, icon: Icon }) =>
          <NavLink end={to === "/"} key={to} to={["/work", "/earnings", "/yukti-ai"].includes(to) ? withOrder(to, context) : to}>
            <Icon size={16} aria-hidden="true" /><span>{t(label)}</span>
          </NavLink>)}
        <details className="mono-more" ref={more} onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}>
          <summary data-active={management.some(item => location.pathname === `/${item.section}`)}>{t("More")} <ChevronDown size={14} aria-hidden="true" /></summary>
          <div className="mono-menu">{management.map(({ section, label, icon: Icon }) => <Link key={section} to={`/${section}`}
            aria-current={location.pathname === `/${section}` ? "page" : undefined}>
            <Icon size={17} aria-hidden="true" /> {t(label)}
          </Link>)}</div>
        </details>
      </nav>
      <div className="header-account">
        <details className="coordinator-menu" ref={profile} onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}>
          <summary className="icon-button coordinator-avatar" role="button" aria-label={t("Coordinator menu")} ref={profileTrigger}>
            {coordinator.name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase() || "C"}
          </summary>
          <div className="coordinator-popover"><strong>{coordinator.name}</strong>
            <Link className="button button--outline" to="/settings"><Settings2 size={17} aria-hidden="true" /> {t("Settings")}</Link>
            <button type="button" className="button button--outline" onClick={signOut}><LogOut size={17} aria-hidden="true" /> {t("Sign out")}</button>
          </div>
        </details>
      </div>
    </header>
    <aside className="mono-dock" aria-label={t("Workspace tools")}>
      <NavLink className="icon-button" to="/settings" aria-label={t("Settings")} title={t("Settings")}><Settings2 size={20} aria-hidden="true" /></NavLink>
      <NotificationBell key={location.pathname} {...notifications} seen={seen} onRead={markRead} />
      <ThemeButton />
      <details className="mono-language" ref={languageMenu} onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
      }}>
        <summary className="icon-button" aria-label={t("Language")} title={t("Language")}><Globe2 size={20} aria-hidden="true" /></summary>
        <div className="mono-menu"><LanguagePicker /></div>
      </details>
    </aside>
    <main id="main-content" className="main" tabIndex={-1}>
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
      <div className="workspace-page" key={location.pathname}>
        <Outlet context={{ ...coordinator, dashboard, notifications } satisfies WorkspaceContext} />
      </div>
    </main>
    <footer className="footer"><span>{t("Synthetic data")}</span>{isLive && <DatabaseBadge />}</footer>
  </div>;
}
