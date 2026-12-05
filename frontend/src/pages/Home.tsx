import { StatusIndicator } from "../components/StatusIndicator";
import { ArrowRight, Boxes, CalendarClock, CheckCircle2, ClipboardList, Clock3, Package, Plus, UsersRound } from "lucide-react";
import { Link, useOutletContext } from "react-router-dom";
import { displayOrderReference } from "../api/orderContext";
import { alertSeverity, AlertCards } from "../components/Notifications";
import type { WorkspaceContext } from "../components/Layout";
import { dateLabel, deadlineLabel, OrderDeadlineStatus, OrderStatus, quantityLabel } from "../components/orderDisplay";
import { Card, State } from "../components/ui";

export default function Home() {
  const { dashboard: { data, error }, notifications } = useOutletContext<WorkspaceContext>();
  const date = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long" }).format(new Date());
  const alertsByPriority = [...notifications.groups].sort((first, second) =>
    Number(alertSeverity(second.items[0]).tone === "critical") - Number(alertSeverity(first.items[0]).tone === "critical"));
  const metrics = [
    { label: "Active orders", value: data?.activeOrders.length, Icon: Package, to: "/orders" },
    { label: "Registered members", value: data?.registeredMembers, Icon: UsersRound, to: "/setup?section=members" },
    { label: "Members with confirmed availability", value: data?.confirmedMembers, Icon: CheckCircle2, to: "/setup?section=members" },
    { label: "Pending handovers", value: data?.pendingHandovers, Icon: Clock3, to: "/work#production-handover" },
  ];

  return <>
    <section className="home-summary" aria-labelledby="today-heading">
      <div className="home-summary-heading">
        <div><p className="muted"><Clock3 size={16} aria-hidden="true" /> {date}</p>
        <h1 id="today-heading">Today’s overview</h1>
        </div>
        <Link className="button" to="/orders/new"><Plus size={19} aria-hidden="true" /> New order</Link>
      </div>
      <dl className="summary-metrics" aria-label="Current workload">
        {metrics.map(({ label, value, Icon, to }, index) => <div key={label} className={`summary-metric${index === 0 ? " summary-metric--primary" : ""}`}>
          <dt><Link to={to}><Icon size={17} aria-hidden="true" /><span>{label}</span><ArrowRight className="today-metric-arrow" size={16} aria-hidden="true" /></Link></dt>
          <dd key={value ?? "unavailable"}>{value ?? <><span aria-hidden="true">—</span><span className="sr-only">Not available</span></>}</dd>
        </div>)}
      </dl>
    </section>
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading dashboard…</State> : <div className="home-columns">
      <section className="home-alerts" aria-labelledby="attention-heading">
        <div className="section-heading"><h2 id="attention-heading">Needs your attention</h2>
          <Link className="inline-link" to="/notifications">All alerts <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <AlertCards groups={alertsByPriority} />
      </section>
      <section className="home-orders" aria-labelledby="active-heading">
        <div className="section-heading"><h2 id="active-heading">Active orders</h2>
          <Link className="inline-link" to="/orders">All orders <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <Card>{data.activeOrders.length ? <ul className="split-list">
          {data.activeOrders.map((order) => {
            const item = order.items[0];
            return <li key={order.id}>
              <div className="spread"><Link className="inline-link home-order-link" to={`/orders/${order.id}`}>
                <strong>{order.customer}</strong><span>{displayOrderReference(order.id)}</span>
              </Link><OrderStatus status={order.status} /></div>
              <div className="progress-row"><span>{item ? `${order.accepted} / ${quantityLabel(item.quantity, item.unit)} accepted` : "Progress unavailable"}</span>
                <span>Due {dateLabel(order.deadline)} · {deadlineLabel(order.deadline)}</span></div>
              <OrderDeadlineStatus order={order} />
              {item && <progress aria-label={`${displayOrderReference(order.id)} accepted progress`} value={order.accepted} max={item.quantity} />}
            </li>;
          })}
        </ul> : <p className="muted">No active orders.</p>}</Card>
      </section>
      <section className="home-materials" aria-labelledby="materials-heading">
        <div className="section-heading"><h2 id="materials-heading"><Boxes size={20} aria-hidden="true" /> Materials</h2>
          <Link className="inline-link" to="/setup?section=materials">View materials <ArrowRight size={16} aria-hidden="true" /></Link>
        </div>
        <Card>{data.materials.length ? <ul className="split-list">{data.materials.map((material) => {
          const free = Math.max(0, Number(material.physical) - Number(material.reserved));
          return <li key={material.id}>
            <div className="spread"><strong>{material.name}</strong><StatusIndicator tone={free ? "safe" : "warning"}>
              {free ? quantityLabel(free, material.unit) + " available" : "No stock available"}</StatusIndicator></div>
            {material.incoming > 0 && <p className="muted">{quantityLabel(material.incoming, material.unit)} expected{material.eta ? ` · ${dateLabel(material.eta)}` : ""}</p>}
          </li>;
        })}</ul> : <p className="muted">No materials to show.</p>}</Card>
      </section>
      <section className="home-production" aria-labelledby="production-heading">
        <div className="section-heading"><h2 id="production-heading"><ClipboardList size={20} aria-hidden="true" /> Production overview</h2>
          <Link className="inline-link" to="/work#production-handover">View work <ArrowRight size={16} aria-hidden="true" /></Link></div>
        <Card><dl className="production-summary">
          <div><dt>Orders in production</dt><dd>{data.activeOrders.filter(order => order.status === "in_production").length}</dd></div>
          <div><dt>Pending handovers</dt><dd>{data.pendingHandovers ?? "—"}</dd></div>
        </dl></Card>
      </section>
      <section className="home-deadlines" aria-labelledby="deadline-heading">
        <div className="section-heading"><h2 id="deadline-heading"><CalendarClock size={20} aria-hidden="true" /> Delivery deadlines</h2></div>
        <Card>{data.activeOrders.length ? <ul className="split-list">
          {[...data.activeOrders].sort((first, second) => Date.parse(first.deadline) - Date.parse(second.deadline)).slice(0, 4).map(order =>
            <li key={order.id} className="spread"><Link className="inline-link" to={`/orders/${encodeURIComponent(order.id)}`}>{displayOrderReference(order.id)} · {order.customer}</Link>
              <span className="muted">{dateLabel(order.deadline)}</span></li>)}
        </ul> : <p className="muted">No active delivery deadlines.</p>}</Card>
      </section>
    </div>}
  </>;
}
