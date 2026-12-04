import { StatusIndicator } from "../components/StatusIndicator";
import { ArrowRight, Boxes, CheckCircle2, Clock3, Package, Plus, UsersRound } from "lucide-react";
import { Link, useOutletContext } from "react-router-dom";
import { isLive } from "../api/client";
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
  const metrics = data && [
    { label: "Active orders", value: data.activeOrders.length, Icon: Package },
    { label: "Registered members", value: data.registeredMembers, Icon: UsersRound },
    { label: "Members with confirmed availability", value: data.confirmedMembers, Icon: CheckCircle2 },
    { label: data.pendingHandovers == null ? "Handovers not available" : "Pending handovers", value: data.pendingHandovers ?? "—", Icon: Clock3 },
  ];

  return <>
    <section className="today" aria-labelledby="today-heading">
      <div className="today-intro">
        <p className="today-date"><Clock3 size={16} aria-hidden="true" /> {date}</p>
        <h1 id="today-heading">Today’s overview</h1>
        <Link className="button today-action" to="/orders/new"><Plus size={19} aria-hidden="true" /> New order</Link>
      </div>
      {metrics && <dl className="today-metrics">
        {metrics.map(({ label, value, Icon }) => <div key={label} className="today-metric">
          <dt><Icon size={17} aria-hidden="true" /><span>{label}</span></dt>
          <dd>{value}</dd>
        </div>)}
      </dl>}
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
              <div className="progress-row"><span>{order.accepted} / {quantityLabel(item.quantity, item.unit)} accepted</span>
                <span>Due {dateLabel(order.deadline)} · {deadlineLabel(order.deadline)}</span></div>
              <OrderDeadlineStatus order={order} />
              <progress aria-label={`${displayOrderReference(order.id)} accepted progress`} value={order.accepted} max={item.quantity} />
            </li>;
          })}
        </ul> : <p className="muted">No active orders.</p>}</Card>
      </section>
      <section className="home-materials" aria-labelledby="materials-heading">
        <div className="section-heading"><h2 id="materials-heading"><Boxes size={20} aria-hidden="true" /> Materials</h2>
          {isLive && <Link className="inline-link" to="/setup?section=materials">Manage <ArrowRight size={16} aria-hidden="true" /></Link>}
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
    </div>}
  </>;
}
