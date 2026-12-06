import { useCallback, useState } from "react";
import { ArrowRight, Plus, Search } from "lucide-react";
import { Link, useOutletContext, useSearchParams } from "react-router-dom";
import { useLanguage } from "../components/Language";
import { displayOrderReference } from "../api/orderContext";
import { daysUntil } from "../api/dates";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { dateLabel, OrderDeadlineStatus, OrderOperationalStatus, quantityLabel } from "../components/orderDisplay";
import { PageHeading, State } from "../components/ui";
import { StatTiles } from "../components/StatTiles";
import { atRisk, combinedValue, confirmed, matchesOrder, orderFilters, orderValue } from "../api/orderInsights";
import type { WorkspaceContext } from "../components/Layout";

const load = async () => {
  const [orders, catalog] = await Promise.all([ordersApi.list(), ordersApi.catalog()]);
  return { orders, catalog };
};

export default function Orders() {
  const { t, language } = useLanguage();
  const [retry, setRetry] = useState(0);
  const [query, setQuery] = useState("");
  const [deadline, setDeadline] = useState("all");
  const [riskOnly, setRiskOnly] = useState(false);
  const [sort, setSort] = useState("deadline");
  const [params] = useSearchParams();
  const fetchOrders = useCallback(() => { void retry; return load(); }, [retry]);
  const { data, error } = useQuery(fetchOrders);
  const { dashboard } = useOutletContext<WorkspaceContext>();
  const requested = params.get("status");
  const status = orderFilters.find(([id]) => id === requested)?.[0] ?? "all";
  const alerts = dashboard.data?.alerts ?? [];
  const locale = language + "-IN";
  const number = new Intl.NumberFormat(locale);
  const currency = new Intl.NumberFormat(locale, { style: "currency", currency: "INR" });
  const count = (key: string) => data && (key !== "risk" || dashboard.data) ? number.format(data.orders.filter(order => matchesOrder(order, key, alerts)).length) : undefined;
  const value = data && combinedValue(data.orders.filter(confirmed));
  const product = (id: string) => data?.catalog.find(variant => variant.id === id)?.label ?? t("Saved product");
  const visible = data?.orders.filter(order => {
    const days = daysUntil(order.deadline);
    return matchesOrder(order, status, alerts) && (!riskOnly || atRisk(order, alerts))
      && (deadline === "all" || (deadline === "overdue" ? days < 0 : days >= 0 && days <= 7))
      && [order.id, displayOrderReference(order.id), order.customer, ...order.items.map(item => product(item.variantId))]
        .some(value => value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  }).sort((a, b) => sort === "value"
    ? (orderValue(b) ?? -1) - (orderValue(a) ?? -1)
    : a.deadline.localeCompare(b.deadline));
  return <>
    <PageHeading title="Orders" description="Check prices, delivery dates and what to do next.">
      <Link className="button" to="/orders/new"><Plus size={18} aria-hidden="true" /> {t("New order")}</Link>
    </PageHeading>
    <StatTiles compact metrics={[
      { label: "Active orders", value: count("active"), detail: "Confirmed or in progress", to: "/orders?status=active" },
      { label: "Pending confirmation", value: count("checked"), detail: "Checked orders awaiting confirmation", to: "/orders?status=checked" },
      { label: "Confirmed order value", value: value === undefined ? undefined : currency.format(value / 100), detail: "Agreed prices for confirmed orders", to: "/orders?status=accepted" },
      { label: "Orders at risk", value: count("risk"), detail: "Open risks or overdue delivery", to: "/orders?status=risk" },
    ]} />
    <nav className="mono-segments" aria-label={t("Order status")}>
      {orderFilters.filter(([id]) => !["active", "accepted"].includes(id) || id === status).map(([id, label]) =>
        <Link key={id} to={id === "all" ? "/orders" : `?status=${id}`} aria-current={id === status ? "page" : undefined}>
          {t(label)} <span>{count(id) ?? "—"}</span>
        </Link>)}
    </nav>
    <div className="mono-order-controls">
      <label className="mono-order-search"><Search size={17} aria-hidden="true" />
        <input type="search" aria-label={t("Search orders")} placeholder={t("Order ID, customer or product")} value={query} onChange={event => setQuery(event.target.value)} />
      </label>
      <label>{t("Deadline")} <select value={deadline} onChange={event => setDeadline(event.target.value)}>
        <option value="all">{t("Any deadline")}</option><option value="week">{t("Next 7 days")}</option><option value="overdue">{t("Overdue")}</option>
      </select></label>
      <label>{t("Sort by")} <select value={sort} onChange={event => setSort(event.target.value)}>
        <option value="deadline">{t("Deadline")}</option><option value="value">{t("Highest order value")}</option>
      </select></label>
      <label><input type="checkbox" checked={riskOnly} onChange={event => setRiskOnly(event.target.checked)} /> {t("At risk")}</label>
    </div>
    {error ? <><State kind="error">{error}</State><button className="button button--outline" onClick={() => setRetry(value => value + 1)}>{t("Try again")}</button></>
      : !data ? <State kind="loading">Loading orders…</State>
        : !visible?.length ? <State kind="empty">{t(data.orders.length ? "No orders match these filters." : "No orders yet. Create an order to get started.")}</State>
          : <div className="mono-table-frame" role="region" aria-label={t("Orders")} tabIndex={0}>
            <table className="mono-order-table">
              <thead><tr>{["Order ID", "Customer", "Products", "Quantity", "Order value", "Production progress", "Deadline", "Status", "Risk", "Actions"].map(label =>
                <th key={label} scope="col">{t(label)}</th>)}</tr></thead>
              <tbody>{visible.map(order => {
                const item = order.items.length === 1 ? order.items[0] : undefined;
                const amount = orderValue(order);
                const url = `/orders/${encodeURIComponent(order.id)}`;
                const reference = displayOrderReference(order.id);
                return <tr key={order.id}>
                  <th scope="row" data-label={t("Order ID")}><Link className="inline-link" to={url}>{reference}</Link></th>
                  <td data-label={t("Customer")}><span className="mono-customer"><span aria-hidden="true">{order.customer.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase()}</span>{order.customer}</span></td>
                  <td data-label={t("Products")}>{order.items.map((line, index) => <div key={index}>{product(line.variantId)}{!item && ` · ${quantityLabel(line.quantity, line.unit, t, locale)}`}</div>)}</td>
                  <td data-label={t("Quantity")}>{item ? quantityLabel(item.quantity, item.unit, t, locale) : t("{count} items", { count: order.items.length })}</td>
                  <td data-label={t("Order value")}>{amount === undefined ? "—" : currency.format(amount / 100)}</td>
                  <td data-label={t("Production progress")}>{item && item.quantity > 0 ? <>
                    <span>{t("{accepted} / {total} accepted", { accepted: order.accepted, total: number.format(item.quantity) })}</span>
                    <progress value={order.accepted} max={item.quantity} aria-label={t("{order} accepted progress", { order: reference })} />
                  </> : "—"}</td>
                  <td data-label={t("Deadline")}>{dateLabel(order.deadline, locale)} <OrderDeadlineStatus order={order} /></td>
                  <td data-label={t("Status")}><OrderOperationalStatus order={order} /></td>
                  <td data-label={t("Risk")}>{atRisk(order, alerts) ? <Link className="inline-link mono-risk" to={url}>{t("At risk")}</Link> : dashboard.data ? "—" : t("Not available")}</td>
                  <td data-label={t("Actions")}><Link className="inline-link" to={url}>{t(order.status === "draft" ? "Check price and delivery" : order.status === "ready" ? "Review dispatch" : "Open order")} <ArrowRight size={15} aria-hidden="true" /></Link></td>
                </tr>;
              })}</tbody>
            </table>
          </div>}
  </>;
}
