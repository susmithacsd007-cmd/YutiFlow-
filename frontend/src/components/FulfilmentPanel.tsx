import { useCallback, useRef, useState, type FormEvent } from "react";
import { ApiError, request, retryKey } from "../api/client";
import { useQuery } from "../api/useQuery";
import { Button, Card, Field, State } from "./ui";
import { dateLabel } from "./orderDisplay";

interface Data {
  available: boolean;
  accepted: number;
  dispatched: number;
  ordered: number;
  status: string;
  revision: number;
  dispatches: { id: number; quantity: number; reference: string; dispatchedOn: string }[];
}

export default function FulfilmentPanel({ orderId, saved }: { orderId: string; saved: () => Promise<void> }) {
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const keys = useRef({dispatch: retryKey(), complete: retryKey()});
  const base = `/orders/${encodeURIComponent(orderId)}`;
  const load = useCallback(() => { void refresh; return request<Data>(`${base}/fulfilment`); }, [base, refresh]);
  const { data, error: loadError } = useQuery(load, true);
  async function submit(event: FormEvent<HTMLFormElement>, action: "dispatch" | "complete") {
    event.preventDefault();
    if (!data || busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const input = action === "dispatch" ? { revision: data.revision, quantity: Number(fields.get("quantity")),
      dispatchedOn: fields.get("date"), reference: fields.get("reference") } :
      { revision: data.revision, confirmed: fields.get("confirmed") === "on", evidence: fields.get("evidence") };
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(`${base}/${action}`, input, keys.current[action](input));
      form.reset();
      keys.current[action] = retryKey();
      setNotice(action === "dispatch" ? "Dispatch recorded in SQLite." : "Delivery confirmed and order closed.");
      setRefresh((value) => value + 1);
      await saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save fulfilment.");
      if (failure instanceof ApiError && failure.status === 409) setRefresh((value) => value + 1);
    } finally {
      setBusy(false);
    }
  }
  if (loadError) return <State kind="error">{loadError}</State>;
  if (!data) return <State kind="loading">Loading fulfilment…</State>;
  if (!data.available) return null;
  const active = ["confirmed", "in_production", "ready"].includes(data.status);
  const available = Math.max(0, Math.min(data.accepted, data.ordered) - data.dispatched);
  return <Card className="ai-form">
    <h2>Dispatch and delivery</h2>
    <p>{data.accepted} accepted · {data.dispatched} dispatched · {data.ordered} ordered</p>
    <p className="muted">Dispatch records physical shipment. Financial settlement is separate.</p>
    {notice && <p role="status">{notice}</p>}
    {error && <State kind="error">{error}</State>}
    {data.dispatches.length > 0 && <ul className="split-list">{data.dispatches.map((row) => <li key={row.id}>
      {row.quantity} units · {dateLabel(row.dispatchedOn)} · {row.reference}
    </li>)}</ul>}
    {active && available > 0 && <form className="order-form ai-form" onSubmit={(event) => submit(event, "dispatch")}>
      <div className="form-grid">
        <Field label="Accepted quantity to dispatch" name="quantity" type="number" min="1" max={String(available)} step="1" required />
        <Field label="Dispatch date" name="date" type="date" required />
        <Field label="Dispatch reference" name="reference" maxLength={120} required />
      </div><Button type="submit" disabled={busy}>Record dispatch</Button>
    </form>}
    {active && data.dispatched === data.ordered && <form className="order-form ai-form" onSubmit={(event) => submit(event, "complete")}>
      <label className="check-field"><input type="checkbox" name="confirmed" required />The customer confirmed delivery of all dispatched units.</label>
      <Field label="Customer delivery evidence" name="evidence" maxLength={500} required />
      <Button type="submit" disabled={busy}>Confirm delivery and close</Button>
    </form>}
  </Card>;
}
