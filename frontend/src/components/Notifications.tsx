import { useLanguage } from "./Language";
import { Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { isLive } from "../api/client";
import { displayOrderReference, withOrder } from "../api/orderContext";
import type { Dashboard } from "../types/orders";
import { formatAlert } from "../locales/alerts";
import { alertTone } from "../api/orderStatus";
import { dateLabel } from "./orderDisplay";
import { Card, State } from "./ui";
import { StatusIndicator, type StatusTone } from "./StatusIndicator";

type Alert = Dashboard["alerts"][number];

export function groupAlerts(alerts: Alert[]) {
  const groups = new Map<string, Alert[]>();
  for (const alert of alerts) {
    const key = JSON.stringify([alert.orderId, alert.category, alert.title]);
    const items = groups.get(key) ?? [];
    if (!items.some((item) => item.detail === alert.detail && item.lastConfirmed === alert.lastConfirmed)) items.push(alert);
    groups.set(key, items);
  }

  return [...groups.entries()].map(([key, items]) => {
    const timestamps = items.map((alert) => Date.parse(alert.lastConfirmed ?? "") || 0);
    const version = JSON.stringify([key, items.map((item) => JSON.stringify([item.detail, item.lastConfirmed])).sort()]);
    return { key, items, version, lastConfirmed: Math.max(...timestamps) };
  }).sort((a, b) => b.lastConfirmed - a.lastConfirmed);
}

type AlertGroup = ReturnType<typeof groupAlerts>[number];

export function alertSeverity(alert: Alert): { tone: StatusTone; label: string } {
  const category = alert.category?.trim().toLowerCase() ?? "";
  const tone = alertTone(category);
  if (/^(resolved|closed)\b/.test(category)) return { tone: "safe", label: "Resolved" };
  if (/^(safe|normal|on track)\b/.test(category)) return { tone: "safe", label: "On track" };
  if (tone === "critical") return { tone, label: "Critical" };
  if (tone === "pending") return { tone, label: "Needs confirmation" };
  return { tone: "warning", label: "Warning" };
}

function alertAction(alert: Alert) {
  const title = alert.title.toLowerCase();
  if (/production|handover|quality/.test(title)) return { path: withOrder("/work", alert.orderId ?? ""), label: "Update progress" };
  if (/availability changed|capacity/.test(title) && isLive) return { path: "/setup?section=members", label: "Review availability" };
  return { path: withOrder("/yukti-ai", alert.orderId ?? ""), label: "Review problem" };
}

export function AlertCards({ groups }: { groups: AlertGroup[] }) {
  const { t, language } = useLanguage();
  if (!groups.length) return <Card className="attention-card severity-safe"><StatusIndicator tone="safe">No active alerts</StatusIndicator><p>No issues need your attention right now.</p></Card>;
  return <div className="attention-list">
    {groups.map(({ key, items }) => {
      const alert = items[0];
      const { tone, label } = alertSeverity(alert);
      const action = alertAction(alert);
      return <Card key={key} className={`attention-card severity-${tone}`}>
        <StatusIndicator tone={tone}>{label}</StatusIndicator>
        <h3>{displayOrderReference(t(alert.title))}</h3>
        {alert.category && <p className="muted">{alert.category}</p>}
        {alert.orderId && <Link className="inline-link" to={`/orders/${encodeURIComponent(alert.orderId)}`}>{displayOrderReference(alert.orderId)}</Link>}
        <ul>{items.map((item) => <li key={JSON.stringify([item.detail, item.lastConfirmed])}>
          <p>{formatAlert(language, item.detail, item.message)}</p>
          {item.lastConfirmed && <p className="muted">Last confirmed {dateLabel(item.lastConfirmed, language + "-IN")}</p>}
        </li>)}</ul>
        <Link className="button button--outline" to={action.path}>{action.label}</Link>
      </Card>;
    })}
  </div>;
}

export interface NotificationData {
  groups: AlertGroup[];
  loaded: boolean;
  error?: string;
}

export function NotificationBell({ groups, loaded, error, seen, onRead }: NotificationData & {
  seen: ReadonlySet<string>;
  onRead: (versions: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const { t, language } = useLanguage();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const latest = groups.slice(0, 4);
  const unread = groups.filter((group) => !seen.has(group.version)).length;

  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return <div className="notification-anchor" ref={root}>
    <button type="button" className="icon-button notification-toggle" ref={trigger}
      aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
      aria-expanded={open} aria-controls="notification-panel"
      onClick={() => setOpen(!open)}>
      <Bell size={20} aria-hidden="true" />
      {unread > 0 && <span className="notification-count" aria-hidden="true">{unread > 99 ? "99+" : unread}</span>}
    </button>
    <section id="notification-panel" aria-label="Recent notifications" className="notification-panel" hidden={!open}>
      <div className="notification-panel-heading"><div><h2>{t("Notifications")}</h2><p className="muted" role="status">{unread} unread</p></div>
        <button className="button button--outline" type="button" disabled={!unread}
          onClick={() => onRead(groups.map(group => group.version))}>Mark all as read</button>
      </div>
      {error ? <State kind="error">{error}</State> : !loaded ? <State kind="loading">Loading notifications…</State> :
        latest.length ? <ul className="notification-list">{latest.map(({ key, version, items }) => {
          const alert = items[0];
          const { tone, label } = alertSeverity(alert);
          return <li className={`severity-${tone}`} key={key}>
            <Link className="notification-item-link" to={alertAction(alert).path} onClick={() => { onRead([version]); setOpen(false); }}>
              <StatusIndicator tone={tone}>{label}</StatusIndicator>
              <strong>{displayOrderReference(t(alert.title))}</strong>
              <p>{formatAlert(language, alert.detail, alert.message)}</p>
              {alert.lastConfirmed && <p className="muted">Last confirmed <time dateTime={alert.lastConfirmed}>{dateLabel(alert.lastConfirmed, language + "-IN")}</time></p>}
            </Link>
          </li>;
        })}</ul> : <p className="muted">No recent notifications.</p>}
      <Link className="button button--outline" to="/notifications" onClick={() => setOpen(false)}>View All Notifications</Link>
    </section>
  </div>;
}
