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

export default function Home() {
  const { t, language } = useLanguage();
  const { dashboard: { data, error }, notifications } = useOutletContext<WorkspaceContext>();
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
    { label: "Registered members", value: data?.registeredMembers, Icon: UsersRound, to: "/setup?section=members" },
    { label: "Members with confirmed availability", value: data?.confirmedMembers, Icon: CheckCircle2, to: "/setup?section=members&view=availability" },
    { label: "Pending handovers", value: data?.pendingHandovers, Icon: Clock3, to: "/work?view=handovers#production-handover" },
  ];

  return <>
    <section className="home-summary" aria-labelledby="today-heading">
      <div className="home-summary-heading">
        <div><p className="muted"><Clock3 size={16} aria-hidden="true" /> {date}</p>
        <h1 id="today-heading">{t("Today’s overview")}</h1>
        </div>
        <Link className="button" to="/orders/new"><Plus size={19} aria-hidden="true" /> {t("New order")}</Link>
      </div>
      <dl className="summary-metrics" aria-label={t("Current workload")}>
        {metrics.map(({ label, value, Icon, to }, index) => <div key={label} className={`summary-metric${index === 0 ? " summary-metric--primary" : ""}`}>
          <dt><Link to={to}><Icon size={17} aria-hidden="true" /><span>{t(label)}</span><ArrowRight className="today-metric-arrow" size={16} aria-hidden="true" /></Link></dt>
          <dd key={value ?? "unavailable"}>{typeof value === "number" ? numbers.format(value) : <><span aria-hidden="true">—</span><span className="sr-only">{t("Not available")}</span></>}</dd>
        </div>)}
      </dl>
    </section>
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading dashboard…</State> : <div className="home-columns">
      <section className="home-alerts" aria-labelledby="attention-heading">
        <div className="section-heading"><h2 id="attention-heading">{t("Needs your attention")}</h2>
          <Link className="inline-link" to="/notifications">{t("All alerts")} <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <AlertCards groups={alertsByPriority} />
      </section>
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
          <Link className="inline-link" to="/setup?section=materials">{t("View materials")} <ArrowRight size={16} aria-hidden="true" /></Link>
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
      <section className="home-production" aria-labelledby="production-heading">
        <div className="section-heading"><h2 id="production-heading"><ClipboardList size={20} aria-hidden="true" /> {t("Production overview")}</h2>
          <Link className="inline-link" to="/work?view=handovers#production-handover">{t("View work")} <ArrowRight size={16} aria-hidden="true" /></Link></div>
        <Card><dl className="production-summary">
          <div><dt>{t("Orders in production")}</dt><dd>{data.activeOrders.filter(productionStarted).length}</dd></div>
        </dl></Card>
      </section>
    </div>}
  </>;
}
