import { StatTiles } from "../components/StatTiles";
import { atRisk, combinedValue, completion, orderValue } from "../api/orderInsights";
import { calendarDay } from "../api/dates";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { useLanguage } from "../components/Language";
import { StatusIndicator } from "../components/StatusIndicator";
import { ArrowRight, Boxes, CheckCircle2, ClipboardList, Clock3, Package, Plus, UsersRound } from "lucide-react";
import { Link, useOutletContext } from "react-router-dom";
import { displayOrderReference } from "../api/orderContext";
import { alertSeverity, AlertCards } from "../components/Notifications";
import type { WorkspaceContext } from "../components/Layout";
import { dateLabel, OrderDeadlineStatus, OrderOperationalStatus, OrderRisk, quantityLabel } from "../components/orderDisplay";
import { Card, State } from "../components/ui";

import { daysUntil, shgTimeZone } from "../api/dates";
import { productionStarted } from "../api/orderStatus";

const loadOrders = () => ordersApi.list();

export default function Home() {
  const { t, language } = useLanguage();
  const { dashboard: { data, error }, notifications } = useOutletContext<WorkspaceContext>();
  const { data: orders, error: orderError } = useQuery(loadOrders);
  const active = data?.activeOrders;
  const currency = new Intl.NumberFormat(language + "-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
  const activeValue = active && combinedValue(active);
  const riskCount = data && data.activeOrders.filter(order => atRisk(order, data.alerts)).length;
  const pending = orders?.filter(order => order.status === "checked").length;
  const acceptedPercent = active && completion(active);
  const byMonth = new Map<string, number>();
  for (const order of active ?? []) {
    const key = calendarDay(order.deadline)?.slice(0, 7);
    const value = orderValue(order);
    if (key && value !== undefined) byMonth.set(key, (byMonth.get(key) ?? 0) + value);
  }
  const months = [...byMonth].sort(([a], [b]) => a.localeCompare(b));
  const maxValue = Math.max(1, ...byMonth.values());
  const date = new Intl.DateTimeFormat(language + "-IN", { timeZone: shgTimeZone, weekday: "long", day: "numeric", month: "long" }).format(new Date());
  const numbers = new Intl.NumberFormat(language + "-IN");
  const quantity = (value: number, unit: string) => quantityLabel(value, unit, t, language + "-IN");
  function deadlineStatus(value: string) {
    const count = daysUntil(value);
    if (!Number.isFinite(count)) return t("Date unavailable");
    if (count === 0) return t("Due today");
    if (count === 1) return t("Due tomorrow");
    if (count === -1) return t("1 day overdue");
    return t(count < 0 ? "{count} days overdue" : "{count} days remaining", { count: Math.abs(count) });
  }
  const alertsByPriority = [...notifications.groups].sort((first, second) =>
    Number(alertSeverity(second.items[0]).tone === "critical") - Number(alertSeverity(first.items[0]).tone === "critical"));
  const metrics = [
    { label: "Active orders", value: data?.activeOrders.length, Icon: Package, to: "/orders?status=active" },
    { label: "Registered members", value: data?.registeredMembers, Icon: UsersRound, to: "/members" },
    { label: "Members with confirmed availability", value: data?.confirmedMembers, Icon: CheckCircle2, to: "/members?view=availability" },
    { label: "Pending handovers", value: data?.pendingHandovers, Icon: Clock3, to: "/work?view=handovers#production-handover" },
  ];

  return <div className="management-home">
    <section className="home-summary" aria-labelledby="today-heading">
      <div className="home-summary-heading">
        <div><p className="muted"><Clock3 size={16} aria-hidden="true" /> {date}</p>
        <h1 id="today-heading">{t("Today’s overview")}</h1>
        </div>
        <div className="actions">
          <Link className="button button--outline" to="/orders">{t("View orders")}</Link>
          <Link className="button" to="/orders/new"><Plus size={19} aria-hidden="true" /> {t("New order")}</Link>
        </div>
      </div>
      <StatTiles metrics={[
        { label: "Active order value", value: activeValue === undefined ? undefined : currency.format(activeValue / 100), detail: "Agreed prices for active orders", to: "/orders?status=active" },
        { label: "Revenue", detail: "Revenue records unavailable", to: "/earnings" },
        { label: "Pending confirmation", value: pending === undefined ? undefined : numbers.format(pending), detail: "Checked orders awaiting confirmation", to: "/orders?status=checked" },
        { label: "Orders at risk", value: riskCount === undefined ? undefined : numbers.format(riskCount), detail: "Open risks or overdue delivery", to: "/orders?status=risk" },
      ]} />
      <dl className="summary-metrics" aria-label={t("Current workload")}>
        {metrics.map(({ label, value, Icon, to }, index) => <div key={label} className={`summary-metric${index === 0 ? " summary-metric--primary" : ""}`}>
          <dt><Link to={to}><Icon size={17} aria-hidden="true" /><span>{t(label)}</span><ArrowRight className="today-metric-arrow" size={16} aria-hidden="true" /></Link></dt>
          <dd key={value ?? "unavailable"}>{typeof value === "number" ? numbers.format(value) : <><span aria-hidden="true">—</span><span className="sr-only">{t("Not available")}</span></>}</dd>
        </div>)}
      </dl>
    </section>
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading dashboard…</State> : <div className="home-columns">
      <div className="home-lane">
      <section className="home-alerts" aria-labelledby="attention-heading">
        <div className="section-heading"><h2 id="attention-heading">{t("Needs your attention")}</h2>
          <Link className="inline-link" to="/notifications">{t("All alerts")} <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <AlertCards groups={alertsByPriority} />
      </section>
      <section className="home-production">
      <Card className="mono-gauge">
        <h2><ClipboardList size={18} aria-hidden="true" /> {t("Production overview")}</h2>
        {acceptedPercent === undefined ? <p className="muted">{t("No comparable production data available.")}</p> : <>
          <svg viewBox="0 0 200 110" aria-hidden="true">
            <path d="M 14,100 A 86,86 0 0 1 186,100" pathLength="100" className="mono-gauge-track" />
            <path d="M 14,100 A 86,86 0 0 1 186,100" pathLength="100" className="mono-gauge-value" strokeDasharray={`${acceptedPercent} 100`} />
          </svg>
          <strong>{new Intl.NumberFormat(language + "-IN", { style: "percent" }).format(acceptedPercent / 100)}</strong>
          <p>{t("Average accepted share across active orders. Each order counts equally.")}</p>
        </>}
        <div className="spread"><span>{t("Orders in production")} <strong>{numbers.format(data.activeOrders.filter(productionStarted).length)}</strong></span>
          <Link className="inline-link" to="/work?view=handovers#production-handover">{t("View work")} <ArrowRight size={16} aria-hidden="true" /></Link></div>
      </Card>
      </section>
      </div>
      <div className="home-lane">
      <section className="home-orders" aria-labelledby="active-heading">
        <div className="section-heading"><h2 id="active-heading">{t("Active orders")}</h2>
          <Link className="inline-link" to="/orders">{t("All orders")} <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <Card>{data.activeOrders.length ? <ul className="split-list">
          {data.activeOrders.map((order) => {
            const item = order.items.length === 1 ? order.items[0] : undefined;
            return <li key={order.id}>
              <div className="spread"><Link className="inline-link home-order-link" to={`/orders/${order.id}`}>
                <strong>{order.customer}</strong><span>{displayOrderReference(order.id)}</span>
              </Link><OrderOperationalStatus order={order} /></div>
              <div className="progress-row"><span>{item ? t("{accepted} / {total} accepted", { accepted: order.accepted, total: quantity(item.quantity, item.unit) }) : t("Progress unavailable")}</span>
                <span>{t("Due {date}", { date: dateLabel(order.deadline, language + "-IN") })} · {deadlineStatus(order.deadline)}</span></div>
              <OrderDeadlineStatus order={order} />
              {item && <progress aria-label={t("{order} accepted progress", { order: displayOrderReference(order.id) })} value={order.accepted} max={item.quantity} role="progressbar" aria-valuenow={order.accepted} aria-valuemin={0} aria-valuemax={item.quantity} />}
              <OrderRisk order={order} alerts={data.alerts} />
            </li>;
          })}
        </ul> : <p className="muted">{t("No active orders.")}</p>}</Card>
      </section>
      <section className="home-materials" aria-labelledby="materials-heading">
        <div className="section-heading"><h2 id="materials-heading"><Boxes size={20} aria-hidden="true" /> {t("Materials")}</h2>
          <Link className="inline-link" to="/materials">{t("View materials")} <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <Card>{data.materials.length ? <ul className="split-list">{data.materials.map((material) => {
          const free = Math.max(0, Number(material.physical) - Number(material.reserved));
          return <li key={material.id}>
            <div className="spread"><strong>{material.name}</strong><StatusIndicator tone={free ? "safe" : "warning"}>
              {free ? t("{amount} free now", { amount: quantity(free, material.unit) }) : t("No free stock")}</StatusIndicator></div>
            {material.incoming > 0 && <p className="muted">{material.eta ? t("{amount} arriving on {date}", { amount: quantity(material.incoming, material.unit), date: dateLabel(material.eta, language + "-IN") }) : t("{amount} incoming", { amount: quantity(material.incoming, material.unit) })}</p>}
          </li>;
        })}</ul> : <p className="muted">{t("No materials to show.")}</p>}</Card>
      </section>
      </div>
    </div>}
    <div className="mono-analysis">
      <Card className="mono-bars">
        <h2>{t("Active order value by delivery month")}</h2>
        {!active || !months.length || activeValue === undefined ? <p className="muted">{t("Order value breakdown unavailable.")}</p> :
          <ul>{months.map(([month, amount]) => {
            const label = new Intl.DateTimeFormat(language + "-IN", { month: "short", year: "numeric", timeZone: shgTimeZone }).format(new Date(month + "-01"));
            return <li key={month} className={months.length === 1 ? "single-month" : undefined}><span>{label}</span>{months.length > 1 && <meter min={0} max={maxValue} value={amount} aria-label={label} />}<strong>{currency.format(amount / 100)}</strong></li>;
          })}</ul>}
      </Card>
      <Card className="mono-distribution">
        <h2>{t("Order distribution")}</h2>
        {orderError ? <p className="muted">{t("Order data unavailable.")}</p> : !orders ? <State kind="loading">Loading orders…</State> :
          !orders.length ? <p className="muted">{t("No orders yet. Create an order to get started.")}</p> :
            <ul>{[...new Set(orders.map(order => order.status))].map(status => {
              const count = orders.filter(order => order.status === status).length;
              const label = status[0].toUpperCase() + status.slice(1).replaceAll("_", " ");
              return <li key={status}><span>{t(label)}</span><strong>{numbers.format(count)}</strong></li>;
            })}</ul>}
      </Card>
    </div>
  </div>;
}
