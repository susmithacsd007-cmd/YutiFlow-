import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { dateTime, workflow, type Order } from "../api/workflow";
import { useLanguage } from "../components/Language";
import { Card, PageHeading, State } from "../components/ui";

export default function PostgresAssistant() {
  const {t, language} = useLanguage();
  const [orders, setOrders] = useState<Order[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    workflow.list().then(rows => { if (active) setOrders(rows); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, []);
  return <div className="postgres-journey">
    <PageHeading title="Yukti AI" description={t("Review order plans, investigate disruptions and compare recovery options.")}>
      <Link to="/orders/new" className="button">{t("Describe a new order")}</Link>
    </PageHeading>
    <Card className="assistant-flow"><h2>{t("Choose an order")}</h2>
      {error && <State kind="error">{error}</State>}
      {!orders && !error && <State kind="loading">Loading orders…</State>}
      {orders?.length === 0 && <State kind="empty">Create an order draft to start an AI review.</State>}
      {orders?.map(order => <article className="assistant-order" key={order.id}>
        <div><h3>{order.customer_name}</h3><p>{t(order.status)} · {t("Due")} {dateTime(order.due_at, language)}</p></div>
        <div className="actions"><Link to={`/orders/${order.id}#yukti-ai`}>{t("Review order")}</Link>
          {["confirmed", "in_production", "ready"].includes(order.status) && <Link to={`/orders/${order.id}#recovery`}>{t("Disruptions and recovery")}</Link>}
        </div>
      </article>)}
    </Card>
  </div>;
}
