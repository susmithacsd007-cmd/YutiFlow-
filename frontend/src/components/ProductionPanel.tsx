import { useLanguage } from "./Language";
import { StatusIndicator } from "./StatusIndicator";
import { displayOrderReference } from "../api/orderContext";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { PackageCheck } from "lucide-react";
import { dateTimeLabel, quantityLabel } from "./orderDisplay";
import { request, retryKey } from "../api/client";
import { Button, Card, EmptyState, Field, LoadError, State } from "./ui";

type Entry = {
  id: number; assigned: number; orderId: string; member: string; task?: string; product?: string; handoverDue: string | null;
  legacyReported: number; legacyAccepted: number; remaining: number; reported: number; received: number;
  accepted: number; rejected: number; reworkPending: number; pendingInspection: number; pendingReinspection: number;
  lastConfirmed: string | null; batches: string[];
  history: {id: number; batch: string; stage: string; quantity: number; at: string; recordedBy: string; reason: string | null; reversesId: number | null}[];
};

export const loadProduction = () => request<Entry[]>("/production");

const stages = {
  report: "Report completed work", receive: "Record products received", inspect: "Inspect batch", rework: "Record rework completion",
  reinspect: "Reinspect batch", confirm: "Confirm current status", combined: "Record received and inspected products",
  reverse: "Correct latest quantity update",
};

function BatchForm({ entry, saved }: { entry: Entry; saved: () => void }) {
  const [stage, setStage] = useState<keyof typeof stages>("report");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef(retryKey());
  const outcomes = ["inspect", "reinspect", "combined"].includes(stage);
  const createsBatch = stage === "report" || stage === "combined";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    const form = event.currentTarget;
    const data = new FormData(form);
    const body = {stage, batch: String(data.get("batch")), quantity: Number(data.get("quantity") ?? 0),
      accepted: Number(data.get("accepted") ?? 0), rejected: Number(data.get("rejected") ?? 0),
      rework: Number(data.get("rework") ?? 0), reason: String(data.get("reason") ?? "")};
    try {
      await request(`/production/${entry.id}`, body, key.current(body));
      form.reset();
      key.current = retryKey();
      saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not record batch update.");
    } finally {
      setBusy(false);
    }
  }

  return <form className="order-form ai-form" onSubmit={submit}>
    <div className="form-grid">
      <div className="field"><label htmlFor={`production-action-${entry.id}`}>Production action</label>
        <select id={`production-action-${entry.id}`} value={stage} onChange={(event) => setStage(event.target.value as keyof typeof stages)}>
          {Object.entries(stages).map(([name, label]) => <option key={name} value={name} disabled={!entry.batches.length && !["report", "combined"].includes(name)}>{label}</option>)}
        </select></div>
      {createsBatch ? <Field key="new" label="New batch reference" name="batch" required maxLength={80} /> :
        <div className="field"><label htmlFor={`production-batch-${entry.id}`}>Existing batch reference</label>
          <select id={`production-batch-${entry.id}`} name="batch" required><option value="">Choose a batch</option>
            {entry.batches.map((batch) => <option key={batch}>{batch}</option>)}</select></div>}
      {!["confirm", "reverse"].includes(stage) && <Field label="Quantity" type="number" name="quantity" min="1" max="100000" step="1" required />}
      {outcomes && <>
        <Field label="Accepted" type="number" name="accepted" min="0" step="1" defaultValue="0" required />
        <Field label="Rejected" type="number" name="rejected" min="0" step="1" defaultValue="0" required />
        <Field label="Needs rework" type="number" name="rework" min="0" step="1" defaultValue="0" required />
      </>}
      {stage === "reverse" && <p className="muted">A correction can change reported work, accepted totals and earnings. Previously dispatched units are protected.</p>}
      <Field label="Reason or note" name="reason" required={stage === "reverse"} maxLength={500}
        hint={outcomes ? "Required if any units are rejected or need rework." : undefined} />
    </div>
    {error && <State kind="error">{error}</State>}
    <Button type="submit" disabled={busy}>{busy ? "Recording…" : "Record batch update"}</Button>
  </form>;
}

export default function ProductionPanel({ data, error, sample, onRefresh }: {
  data?: Entry[]; error?: string; sample: boolean; onRefresh: () => void;
}) {
  const { t } = useLanguage();
  const [params] = useSearchParams();
  const { hash, key } = useLocation();
  const [openAllocation, setOpenAllocation] = useState<number>();
  const [notice, setNotice] = useState("");
  const order = params.get("order");
  const pendingOnly = params.get("view") === "handovers";
  const relevant = data?.filter(entry => {
    if (order && entry.orderId !== order) return false;
    if (!pendingOnly) return true;
    const reversed = new Set(entry.history.map(update => update.reversesId));
    const batches = new Map<string, number>();
    for (const update of entry.history) {
      if (reversed.has(update.id) || !["report", "receive"].includes(update.stage)) continue;
      batches.set(update.batch, (batches.get(update.batch) ?? 0) + (update.stage === "report" ? update.quantity : -update.quantity));
    }
    return [...batches.values()].some(balance => balance > 0);
  });
  const requestedId = /^#production-assignment-(\d+)$/.exec(hash)?.[1];
  const canOpen = Boolean(!error && relevant?.some(entry => String(entry.id) === requestedId));
  useEffect(() => {
    if (hash === "#production-handover") document.getElementById("production-handover")?.focus();
    if (!requestedId || !canOpen) return;
    setOpenAllocation(Number(requestedId));
    document.getElementById(`production-assignment-${requestedId}`)?.focus();
  }, [hash, key, requestedId, canOpen]);
  return <Card className="ai-form">
    <div className="spread"><h2>{t(pendingOnly ? "Pending handovers" : "Production and handover")}</h2>
      {pendingOnly && <Link className="inline-link" to="/work#production-handover">Show all production</Link>}
      {!sample && <Link className="inline-link" to="/setup?section=members&view=availability">Update availability</Link>}</div>
    {notice && <p role="status" className="confirmation-notice ai-form">{notice}</p>}
    {error ? <LoadError message={error} onRetry={onRefresh} /> : !sample && !data ? <State kind="loading">Loading production…</State> :
      !relevant?.length ? <EmptyState icon={PackageCheck} title={pendingOnly && data ? "No pending handovers" : "Track production and handovers"}
        description={pendingOnly && !data ? "Saved handover records are unavailable in this workspace."
          : "After work is assigned, record completed quantities and what members hand over here."} /> :
      <ul className="split-list">{relevant.map((entry) => <li key={entry.id} id={`production-assignment-${entry.id}`} tabIndex={-1}>
        <div className="spread"><strong>{entry.member}{entry.product ? ` · ${entry.product}` : ""}{entry.task ? ` · ${entry.task}` : ""}</strong><Link className="inline-link" to={`/orders/${entry.orderId}`}>{displayOrderReference(entry.orderId)}</Link></div>
        <dl className="quote-values production-counts">
          <div><dt>Assigned</dt><dd>{entry.assigned}</dd></div>
          <div><dt>Reported</dt><dd>{entry.reported + entry.legacyReported}</dd></div>
          <div><dt>Received</dt><dd>{entry.received}</dd></div>
          <div><dt>Accepted</dt><dd>{entry.accepted + entry.legacyAccepted}</dd></div>
        </dl>
        {entry.reworkPending > 0
          ? <StatusIndicator tone="warning">{entry.reworkPending} awaiting rework</StatusIndicator>
          : entry.pendingInspection + entry.pendingReinspection > 0
            ? <StatusIndicator tone="pending">{entry.pendingInspection + entry.pendingReinspection} awaiting quality check</StatusIndicator>
            : entry.accepted + entry.legacyAccepted >= entry.assigned && entry.assigned > 0
              ? <StatusIndicator tone="safe">Assigned units accepted</StatusIndicator>
              : <StatusIndicator tone="pending">Production in progress</StatusIndicator>}
        <details className="ai-form"><summary>Production and quality details</summary>
          <p>{entry.remaining} remaining to report · {entry.rejected} rejected · {entry.reworkPending} awaiting rework</p>
          <p>{entry.pendingInspection} awaiting inspection · {entry.pendingReinspection} awaiting reinspection</p>
          {entry.legacyReported > 0 && <p className="muted">{entry.legacyReported} previously reported units have no separate handover history.</p>}
        </details>
        {entry.handoverDue && <p className="muted">Handover due {dateTimeLabel(entry.handoverDue)}</p>}
        <p className="muted">{entry.lastConfirmed ? `Last confirmed ${dateTimeLabel(entry.lastConfirmed)}` : "Awaiting a staged update"}</p>
        <Button className="ai-form" aria-expanded={openAllocation === entry.id} onClick={() => setOpenAllocation(openAllocation === entry.id ? undefined : entry.id)}>Update work</Button>
        {openAllocation === entry.id && <div>
          <BatchForm entry={entry} saved={() => {setNotice("Batch update saved."); onRefresh();}} />
          {entry.history.length > 0 && <details className="ai-form"><summary>Batch history</summary><ul className="split-list">{entry.history.map((update) => <li key={update.id}>
            {update.batch} · {update.stage} · {quantityLabel(update.quantity, "unit")} · {update.recordedBy} · {dateTimeLabel(update.at)}
            {update.reversesId && ` · reverses #${update.reversesId}`}{update.reason && ` · ${update.reason}`}
          </li>)}</ul></details>}
        </div>}
      </li>)}</ul>}
  </Card>;
}
