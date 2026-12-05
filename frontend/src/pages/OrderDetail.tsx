import { StatusIndicator } from "../components/StatusIndicator";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import type { WorkspaceContext } from "../components/Layout";
import FulfilmentPanel from "../components/FulfilmentPanel";
import { displayOrderReference, withOrder } from "../api/orderContext";
import { isLive, retryKey } from "../api/client";
import { ordersApi, postgresOrderMode } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { dateLabel, money, orderLabel, OrderDeadlineStatus, OrderOperationalStatus, OrderRisk } from "../components/orderDisplay";
import { Button, Card, State } from "../components/ui";
import type { Evaluation, Order, Variant } from "../types/orders";

function Quote({ result, order }: { result: Evaluation; order: Order }) {
  return <>
    <div className="spread"><h3>Price check</h3>
      <StatusIndicator tone={result.feasible ? "safe" : "warning"}>{result.feasible ? (isLive ? "Feasible in backend estimate" : "Feasible in sample estimate") : "Resources insufficient"}</StatusIndicator>
    </div>
    {result.items.map((line, index) => <section className="quote-line" key={index}>
      <h4>{line.label}</h4>
      <dl className="quote-values">
        {[
          ["Materials", money(line.materialCents)], ["Labour", money(line.labourCents)], ["Overhead", money(line.overheadCents)],
          ["Total unit cost", money(line.costCents)], ["Amount left after unit costs", money(line.offeredCents - line.costCents)], ["Offered unit price", money(line.offeredCents)], ["Recommended minimum price", money(line.floorCents)],
          ["Share of price left after costs", line.marginPercent === null ? "Unavailable at zero price" : `${line.marginPercent.toFixed(1)}%`],
          ["Feasible quantity", `${line.feasibleQuantity} / ${order.items[index].quantity} ${line.unit}`],
        ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {line.belowFloor && <StatusIndicator tone="warning">Below price floor</StatusIndicator>}
    </section>)}
    <div className="quote-notes">
      <h4>Delivery check</h4>
      <p>{result.limitingResources.length ? result.limitingResources.join(", ") : "None in this estimate."}</p>
      <h4>Assumptions</h4>
      <ul>{result.assumptions.map((assumption) => <li key={assumption}>{assumption}</li>)}</ul>
    </div>
  </>;
}

function OrderDetail({ initial, catalog }: { initial: Order; catalog: Variant[] }) {
  const { data: postgres } = useQuery(postgresOrderMode);
  const { dashboard } = useOutletContext<WorkspaceContext>();
  const requestKey = useRef(retryKey());
  const [order, setOrder] = useState(initial);
  const [result, setResult] = useState<Evaluation>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<"evaluate" | "confirm">();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const multiItemBlocked = order.items.length > 1 && !ordersApi.supportsMultiItemConfirmation;
  const belowFloor = result?.items.some((item) => item.belowFloor) ?? false;

  async function evaluate() {
    setBusy("evaluate");
    setError("");
    setResult(undefined);
    setAcknowledged(false);
    setReason("");
    try {
      setResult(await ordersApi.evaluate(order.id));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not evaluate order.");
    } finally {
      setBusy(undefined);
    }
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !result?.feasible || multiItemBlocked || (belowFloor && (!acknowledged || !reason.trim()))) return;
    setBusy("confirm");
    setError("");
    try {
      const input = { revision: result.revision, acknowledged, reason };
      setOrder(await ordersApi.confirm(order.id, input, requestKey.current(input)));
      setNotice(isLive ? "Order confirmed. Assign work separately." : "Order confirmed in this sample workspace.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not confirm order.");
    } finally {
      setBusy(undefined);
    }
  }

  return <>
    <Link className="inline-link back-link" to="/orders">← Orders</Link>
    <div className="order-heading">
      <div><h1>{displayOrderReference(order.id)}</h1><p className="muted">{order.customer} · Due {dateLabel(order.deadline)}</p></div>
      <div className="actions"><OrderOperationalStatus order={order} /><OrderDeadlineStatus order={order} /></div>
    </div>
    {postgres && ["draft", "checked"].includes(order.status) &&
      <Link className="button button--outline" to={`/orders/${encodeURIComponent(order.id)}/edit`}>Edit draft</Link>}
    {order.status !== "draft" && <nav className="actions ux-order-links" aria-label="Order actions">
      <Link className="button button--outline" to={withOrder("/work", order.id)}>Record work</Link>
      <Link className="button button--outline" to={withOrder("/yukti-ai", order.id)}>Review a problem</Link>
      <Link className="button button--outline" to={withOrder("/earnings", order.id)}>Check earnings</Link>
    </nav>}
    <OrderRisk order={order} alerts={dashboard.data?.alerts ?? []} />
    {notice && <p className="confirmation-notice" role="status">{notice}</p>}
    <Card>
      <h2>Order items</h2>
      <ul className="split-list">
        {order.items.map((item, index) => <li key={index}>
          <strong>{orderLabel(item, catalog)}</strong>
          <p>{item.quantity} {item.unit} · ₹{item.offeredPrice} per {item.unit}</p>
          {order.items.length === 1 && ["confirmed", "in_production", "ready", "delivered", "closed"].includes(order.status) &&
            <p className="muted">{order.accepted} accepted</p>}
        </li>)}
      </ul>
      {order.priceOverride && <p className="muted">Below-floor reason: {order.priceOverride}</p>}
    </Card>
    {isLive && !["draft","checked","cancelled"].includes(order.status) &&
      <FulfilmentPanel orderId={order.id} saved={async () => {
        const updated = await ordersApi.get(order.id);
        if (updated) setOrder(updated);
      }} />}
    {order.status === "draft" && <Card className="evaluation">
      <div className="spread"><h2>Price and feasibility</h2>
        <Button className="button--outline" disabled={Boolean(busy)} onClick={evaluate}>{result ? "Evaluate again" : "Evaluate order"}</Button>
      </div>
      {busy === "evaluate" && <State kind="loading">Evaluating the draft…</State>}
      {!busy && !result && <p className="muted">Evaluate this draft before confirming.</p>}
      {error && <State kind="error">{error}</State>}
      {result && <>
        <Quote result={result} order={order} />
        <form className="confirm-form" onSubmit={confirm} aria-busy={busy === "confirm"}>
          {multiItemBlocked && <p className="muted">Multi-item confirmation is unavailable until backend support is verified.</p>}
          {belowFloor && !multiItemBlocked && <div className="price-acknowledgment">
            <label className="check-field"><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />
              <span>I acknowledge that the offered price is below the price floor.</span></label>
            <div className="field">
              <label htmlFor="price-reason">Reason for accepting a below-floor price</label>
              <textarea id="price-reason" value={reason} onChange={(event) => setReason(event.target.value)} required rows={3} maxLength={500} />
            </div>
          </div>}
          {!result.feasible && <p className="muted">Confirmation is unavailable while shared resources are insufficient.</p>}
          <Button type="submit" disabled={Boolean(busy) || !result.feasible || multiItemBlocked || (belowFloor && (!acknowledged || !reason.trim()))}>
            {busy === "confirm" ? "Confirming…" : "Confirm order"}
          </Button>
        </form>
      </>}
    </Card>}
  </>;
}

export default function OrderDetailPage() {
  const { orderId } = useParams();
  const load = useCallback(async () => {
    const [order, catalog] = await Promise.all([ordersApi.get(orderId ?? ""), ordersApi.catalog()]);
    return { order, catalog };
  }, [orderId]);
  const { data, error } = useQuery(load);
  if (error) return <State kind="error">{error}</State>;
  if (!data) return <State kind="loading">Loading order…</State>;
  if (!data.order) return <><Link className="inline-link back-link" to="/orders">← Orders</Link><State kind="empty">Order not found.</State></>;
  return <OrderDetail key={data.order.id} initial={data.order} catalog={data.catalog} />;
}
