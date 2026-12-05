import { useLanguage } from "../components/Language";
import { Plus } from "lucide-react";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { isLive, retryKey } from "../api/client";
import { editPostgresDraft, ordersApi, postgresOrderMode } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { Button, Card, Field, PageHeading, State } from "../components/ui";
import OrderIntake from "../components/OrderIntake";
import type { Order, Variant } from "../types/orders";
import type { IntakeProposal } from "../types/orderIntake";

interface DraftRow {
  key: number;
  variantId: string;
  versionId: string;
  quantity: string;
  offeredPrice: string;
}

function blankRow(key: number): DraftRow {
  return { key, variantId: "", versionId: "", quantity: "", offeredPrice: "" };
}

function DraftForm({ catalog, order, singleItem }: { catalog: Variant[]; order?: Order; singleItem: boolean }) {
  const [customer, setCustomer] = useState(order?.customer ?? "");
  const [deadline, setDeadline] = useState(order?.deadline.slice(0, 10) ?? "");
  const [items, setItems] = useState(order ? order.items.map((item, index) => ({
    ...item, key: index + 1, quantity: String(item.quantity),
  })) : [blankRow(1)]);
  const nextKey = useRef(items.length + 1);
  const form = useRef<HTMLFormElement>(null);
  const requestKey = useRef(retryKey());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const { t } = useLanguage();

  function update(key: number, values: Partial<DraftRow>) {
    setItems((rows) => rows.map((row) => row.key === key ? { ...row, ...values } : row));
  }

  function applyIntake(proposal: IntakeProposal) {
    const existing = items.filter(item => item.variantId || item.versionId || item.quantity || item.offeredPrice);
    if (singleItem && existing.length + proposal.items.length > 1) return "The form already has an item. Review or clear it before adding another.";
    if (existing.length + proposal.items.length > 20) return "A draft can have up to 20 items. Review the current items before adding more.";
    if (proposal.customer) setCustomer(current => current || proposal.customer || "");
    if (proposal.deadline) setDeadline(current => current || proposal.deadline || "");
    if (proposal.items.length) {
      setItems([...existing, ...proposal.items.map(item => ({
        key: nextKey.current++,
        variantId: item.variantId ?? "",
        versionId: item.versionId ?? "",
        quantity: item.quantity?.toString() ?? "",
        offeredPrice: item.offeredUnitPrice ?? "",
      }))]);
    }
    return undefined;
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const input = { customer, deadline, items: items.map((item) => ({
        variantId: item.variantId, versionId: item.versionId, quantity: Number(item.quantity),
        unit: catalog.find((variant) => variant.id === item.variantId)?.versions.find((version) => version.id === item.versionId)?.unit ?? "",
        offeredPrice: item.offeredPrice,
      })) };
      const saved = order
        ? await editPostgresDraft(order.id, { ...input, revision: order.revision }, requestKey.current(input))
        : await ordersApi.saveDraft(input, requestKey.current(input));
      navigate(`/orders/${saved.id}`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save draft.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="order-form">
  {!order && <OrderIntake catalog={catalog} singleItem={singleItem} onApply={applyIntake}
    onManual={() => form.current?.querySelector("input")?.focus()} />}
  <form ref={form} className="order-form" onSubmit={save} aria-busy={busy}>
    <Card>
      <h2>{t("Order details")}</h2>
      <div className="form-grid">
        <Field label={t("Customer")} value={customer} onChange={(event) => setCustomer(event.target.value)} required maxLength={120} />
        <Field label={t("Delivery deadline")} type="date" min={isLive ? undefined : "2026-12-03"} value={deadline} onChange={(event) => setDeadline(event.target.value)} required />
      </div>
    </Card>
    <Card>
      <div className="spread"><h2>{t("Order items")}</h2>{!singleItem && <Button className="button--outline" onClick={() => {
        const key = nextKey.current++;
        setItems((rows) => [...rows, blankRow(key)]);
      }}><Plus size={17} aria-hidden="true" /> Add item</Button>}</div>
      {items.map((item, index) => {
        const versions = catalog.find((variant) => variant.id === item.variantId)?.versions ?? [];
        const unit = versions.find((version) => version.id === item.versionId)?.unit;
        return <fieldset className="item-fields" key={item.key}>
          <legend>Item {index + 1}</legend>
          <div className="form-grid">
            <div className="field">
              <label htmlFor={`variant-${item.key}`}>Product, size and colour</label>
              <select id={`variant-${item.key}`} value={item.variantId} required onChange={(event) => {
                const variantId = event.target.value;
                update(item.key, { variantId, versionId: catalog.find((variant) => variant.id === variantId)?.versions[0]?.id ?? "" });
              }}>
                <option value="">Select a variant</option>
                {catalog.map((variant) => <option key={variant.id} value={variant.id}>{variant.label}</option>)}
              </select>
            </div>
            <details className="field" key={item.variantId} open={item.variantId && !item.versionId ? true : undefined}>
              <summary>Production method (advanced)</summary>
              <label htmlFor={`version-${item.key}`}>Production method</label>
              <select id={`version-${item.key}`} value={item.versionId} disabled={!versions.length} required onChange={(event) => update(item.key, { versionId: event.target.value })}>
                <option value="">Select a version</option>
                {versions.map((version) => <option key={version.id} value={version.id}>{version.label}</option>)}
              </select>
            </details>
            <Field label={t("Quantity")} type="number" min="1" max="100000" step="1" value={item.quantity} onChange={(event) => update(item.key, { quantity: event.target.value })} required />
            <Field label={t("Unit")} value={unit ?? ""} placeholder="From the saved production method" readOnly />
            <Field label="Offered unit price (₹)" inputMode="decimal" value={item.offeredPrice}
              onChange={(event) => update(item.key, { offeredPrice: event.target.value })} pattern="[0-9]{1,7}(\.[0-9]{1,2})?" required />
          </div>
          {items.length > 1 && <Button className="button--outline" aria-label={`Remove item ${index + 1}`}
            onClick={() => setItems((rows) => rows.filter((row) => row.key !== item.key))}>Remove item</Button>}
        </fieldset>;
      })}
      {items.length > 1 && !ordersApi.supportsMultiItemConfirmation && <p className="muted">You can save and check this draft. Confirm each product in a separate order until shared scheduling is supported.</p>}
    </Card>
    {error && <State kind="error">{error}</State>}
    <div className="actions">
      <Button type="submit" disabled={busy}>{busy ? "Saving draft…" : t("Save draft")}</Button>
      <Link className="button button--outline" to="/orders">{t("Cancel")}</Link>
    </div>
  </form></div>;
}

export default function NewOrder() {
  const { t } = useLanguage();
  const { orderId } = useParams();
  const load = useCallback(async () => {
    const [catalog, postgres, order] = await Promise.all([
      ordersApi.catalog(), postgresOrderMode(), orderId ? ordersApi.get(orderId) : undefined,
    ]);
    return { catalog, postgres, order };
  }, [orderId]);
  const { data, error } = useQuery(load);
  return <>
    <Link className="inline-link back-link" to="/orders">← Orders</Link>
    <PageHeading title={orderId ? "Edit draft" : t("New order")} description="Save the draft, then check the price and delivery date." />
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading manufacturing profiles…</State> :
      orderId && (!data.postgres || !data.order || !["draft", "checked"].includes(data.order.status))
        ? <State kind="empty">This order is unavailable for editing.</State>
        : data.catalog.length ? <DraftForm key={orderId} catalog={data.catalog} order={data.order} singleItem={data.postgres} />
          : <State kind="empty">No manufacturing profiles are available.</State>}
  </>;
}
