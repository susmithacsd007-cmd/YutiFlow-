import { displayOrderReference } from "../api/orderContext";
import { ArrowRight, Plus } from "lucide-react";
import { Link } from "react-router-dom";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { dateLabel, OrderDeadlineStatus, OrderStatus, quantityLabel } from "../components/orderDisplay";
import { Card, PageHeading, State } from "../components/ui";

const load = async () => {
  const [orders, catalog] = await Promise.all([ordersApi.list(), ordersApi.catalog()]);
  return { orders, catalog };
};

export default function Orders() {
  const { data, error } = useQuery(load);
  return <>
    <PageHeading title="Orders" description="Check prices, delivery dates and what to do next.">
      <Link className="button" to="/orders/new"><Plus size={18} aria-hidden="true" /> New order</Link>
    </PageHeading>
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading orders…</State> :
      data.orders.length === 0 ? <State kind="empty">No orders yet. Create an order to get started.</State> :
      <ul className="order-list">
        {[...data.orders].reverse().map((order) => {
          const action = order.status === "draft" ? "Check price and delivery" : order.status === "ready" ? "Review dispatch" : "Open order";
          return <li key={order.id}><Link className="order-row-link" to={`/orders/${order.id}`}><Card className="order-list-card">
            <div className="order-identity">
              <div className="spread"><strong>{order.customer}</strong><OrderStatus status={order.status} /></div>
              <p className="muted">{displayOrderReference(order.id)}</p>
              <p>{order.items.map((item) => `${quantityLabel(item.quantity, item.unit)} · ${data.catalog.find((variant) => variant.id === item.variantId)?.label ?? "Saved product"}`).join(" / ")}</p>
            </div>
            <div><p className="muted">Due {dateLabel(order.deadline)}</p><OrderDeadlineStatus order={order} /></div>
            <span className="order-row-action">{action} <ArrowRight size={16} aria-hidden="true" /></span>
          </Card></Link></li>;
        })}
      </ul>}
  </>;
}
