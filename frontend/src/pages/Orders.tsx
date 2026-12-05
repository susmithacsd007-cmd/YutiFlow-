import { useLanguage } from "../components/Language";
import { displayOrderReference } from "../api/orderContext";
import { ArrowRight, Plus } from "lucide-react";
import { Link, useOutletContext, useSearchParams } from "react-router-dom";
import type { WorkspaceContext } from "../components/Layout";
import { isActiveOrder } from "../api/orderStatus";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { dateLabel, OrderDeadlineStatus, OrderOperationalStatus, OrderRisk, quantityLabel } from "../components/orderDisplay";
import { Card, PageHeading, State } from "../components/ui";

const load = async () => {
  const [orders, catalog] = await Promise.all([ordersApi.list(), ordersApi.catalog()]);
  return { orders, catalog };
};

export default function Orders() {
  const { t, language } = useLanguage();
  const { data, error } = useQuery(load);
  const { dashboard } = useOutletContext<WorkspaceContext>();
  const [params] = useSearchParams();
  const activeOnly = params.get("status") === "active";
  const visible = data?.orders.filter(order => !activeOnly || isActiveOrder(order));
  return <>
    <PageHeading title={t(activeOnly ? "Active orders" : "Orders")} description="Check prices, delivery dates and what to do next.">
      <Link className="button" to="/orders/new"><Plus size={18} aria-hidden="true" /> {t("New order")}</Link>
    </PageHeading>
    {activeOnly && <Link className="inline-link back-link" to="/orders">{t("Show all orders")}</Link>}
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading orders…</State> :
      !visible?.length ? <State kind="empty">{t(activeOnly ? "No active orders." : "No orders yet. Create an order to get started.")}</State> :
      <ul className="order-list">
        {[...visible].reverse().map((order) => {
          const action = order.status === "draft" ? "Check price and delivery" : order.status === "ready" ? "Review dispatch" : "Open order";
          return <li key={order.id}><Link className="order-row-link" to={`/orders/${order.id}`}><Card className="order-list-card">
            <div className="order-identity">
              <div className="spread"><strong>{order.customer}</strong><OrderOperationalStatus order={order} /></div>
              <p className="muted">{displayOrderReference(order.id)}</p>
              <p>{order.items.map((item) => `${quantityLabel(item.quantity, item.unit)} · ${data.catalog.find((variant) => variant.id === item.variantId)?.label ?? "Saved product"}`).join(" / ")}</p>
            </div>
            <div><p className="muted">{t("Due {date}", { date: dateLabel(order.deadline, language + "-IN") })}</p><OrderDeadlineStatus order={order} /></div>
            <span className="order-row-action">{t(action)} <ArrowRight size={16} aria-hidden="true" /></span>
          </Card></Link><OrderRisk order={order} alerts={dashboard.data?.alerts ?? []} /></li>;
        })}
      </ul>}
  </>;
}
