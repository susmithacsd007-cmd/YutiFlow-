import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import PostgresOrderEntry from "../components/PostgresOrderEntry";
import { MonthlyOrderProfit } from "../components/OrderProfit";
import { dateTime, workflow, type Options, type Order } from "../api/workflow";
import { Button, Card, PageHeading, State } from "../components/ui";
import { useLanguage } from "../components/Language";
import { RefreshCw } from "lucide-react";

export default function PostgresOrders({create = false, title = "Orders"}: {create?: boolean; title?: string}) {
  const { t, language } = useLanguage();
  const [orders,setOrders] = useState<Order[]>();
  const [options,setOptions] = useState<Options>();
  const [error,setError] = useState("");
  const [refresh,setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    Promise.all([create ? Promise.resolve(undefined) : workflow.list(),workflow.options()]).then(([list,choices]) => {
      if (active) { setOrders(list); setOptions(choices); }
    }).catch((e: Error) => { if(active) setError(e.message); });
    return () => { active=false; };
  },[create,refresh]);

  if (create) return <div className="new-order-page">
    <PageHeading title="New order"><Link to="/orders">{t("All orders")}</Link></PageHeading>
    {error && <State kind="error"><p>{error}</p><Button onClick={() => setRefresh(value => value + 1)}>Try again</Button></State>}
    {!options && !error && <State kind="loading">Loading orders and catalogue…</State>}
    {options && <PostgresOrderEntry options={options} reload={() => setRefresh(value => value + 1)}/>}
  </div>;

  return <>
    <PageHeading title={title}>
      <div className="workspace-heading-tools">
        {title === "Orders" && <Link className="button" to="/orders/new">{t("New order")}</Link>}
        <Button className="button--outline corner-refresh" aria-label="Refresh" title="Refresh" onClick={() => setRefresh(n=>n+1)}><RefreshCw size={17} aria-hidden="true"/></Button>
      </div>
    </PageHeading>
    {error && <State kind="error">{error}</State>}
    {!options && !error && <State kind="loading">Loading orders and catalogue…</State>}
    <div className="workspace-stack">
      {title === "Earnings and payouts" && <MonthlyOrderProfit/>}
      {orders && <Card><h2>{t(title === "Orders" ? "Order progress" : "Choose an order")}</h2>
        {!orders.length && <p>{t("No orders yet.")}</p>}
        <ul className="split-list">{orders.map(o=><li key={o.id} className="workflow-reference"><Link to={`/orders/${o.id}${title === "Orders" ? "" : "#payout"}`}><strong>{o.customer_name}</strong></Link><p>{t(o.status)} · {t("Due")} {dateTime(o.due_at, language)}</p><small>{o.order_no}</small></li>)}</ul>
      </Card>}
    </div>
  </>;
}
