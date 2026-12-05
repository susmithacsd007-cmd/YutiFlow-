import { useLanguage } from "../components/Language";
import { Banknote, CircleCheck, ClipboardList, Clock3, UsersRound, Wallet } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { displayOrderReference, validOrderContext } from "../api/orderContext";
import { useCallback, useRef, useState, type FormEvent, type ReactNode } from "react";
import { isLive, retryKey } from "../api/client";
import { earningsApi, type Earnings } from "../api/earnings";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { dateLabel, money } from "../components/orderDisplay";
import { Button, Card, EmptyState, Field, LoadError, OverviewMetrics, PageHeading, State } from "../components/ui";

const value = (data: FormData, name: string) => String(data.get(name) ?? "").trim();

function Write({ path, label, payload, saved, children }: {
  path: string; label: string; payload: (data: FormData) => unknown; saved: () => void; children?: ReactNode;
}) {
  const key = useRef(retryKey());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    try {
      const body = payload(new FormData(form));
      await earningsApi.write(path, body, key.current(body));
      form.reset();
      key.current = retryKey();
      saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }
  return <form className="order-form ai-form" onSubmit={submit}>
    {children}{error && <State kind="error">{error}</State>}
    <Button type="submit" disabled={busy}>{busy ? "Saving…" : label}</Button>
  </form>;
}

function StatementView({ data, saved }: { data: Earnings; saved: () => void }) {
  const { t } = useLanguage();
  const [member, setMember] = useState("");
  const current = data.revisions[0];
  const statement = data.statements.find((row) => String(row.memberId) === member);
  const included = current?.statements.some((row) => String(row.memberId) === member);
  const reviews = current?.reviews.filter((row) => String(row.memberId) === member) ?? [];
  const payments = data.payments.filter((row) => String(row.memberId) === member);
  return <Card>
    <h2>{t("Individual member earnings")}</h2>
    <p className="muted">Open one statement with the member. Reviews are recorded by the coordinator on their behalf.</p>
    <div className="field ai-form"><label htmlFor="earnings-member">Member statement</label>
      <select id="earnings-member" value={member} onChange={(event) => setMember(event.target.value)}>
        <option value="">Select a member privately</option>
        {data.statements.map((row) => <option key={row.memberId} value={row.memberId}>{row.name}</option>)}
      </select>
    </div>
    {statement && <>
      <div className="print-statement">
        <h3 className="ai-form">{statement.name} · {displayOrderReference(data.orderId)}</h3>
        <p className="muted">Synthetic data · Verified eligible earnings from accepted units</p>
        <dl className="quote-values">
          {[["Eligible earnings", statement.eligibleCents], ["Advances", statement.advanceCents ?? 0],
            ["Recorded payments", statement.paidCents ?? 0], ["Pending", statement.pendingCents ?? 0]]
          .map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{money(Number(amount))}</dd></div>)}
        </dl>
        <ul className="split-list">{statement.lines.map((line) => <li key={line.allocationId}>
          Allocation #{line.allocationId} · {line.accepted} accepted × ₹{line.rate} = {money(line.eligibleCents)}
        </li>)}</ul>
      </div>
      <div className="actions ai-form"><Button className="button--outline" onClick={() => window.print()}>Print selected statement</Button>
        <Button className="button--outline" onClick={() => setMember("")}>Close statement</Button></div>
      <h3 className="ai-form">Assisted review</h3>
      {reviews.length > 0 && <ul className="split-list">{reviews.map((row, index) => <li key={index}>
        {row.status} · {row.source} · {dateLabel(row.recordedAt)} · Coordinator #{row.recordedBy}<p>{row.note}</p>
      </li>)}</ul>}
      {current?.current && !current.approvedAt && included && <Write key={`review-${member}-${current.id}`} path={`/settlements/${current.id}/reviews`}
        label="Record assisted review" saved={saved} payload={(form) => ({memberId: statement.memberId, status: value(form, "status"),
          source: value(form, "source"), note: value(form, "note")})}>
        <div className="form-grid">
          <div className="field"><label htmlFor="review-status">Review outcome</label><select id="review-status" name="status" required>
            <option value="reviewed">Reviewed</option><option value="agreed">Member agreed</option>
            <option value="objected">Member objected</option><option value="resolved">Objection resolved</option></select></div>
          <div className="field"><label htmlFor="review-source">Confirmation source</label><select id="review-source" name="source" required>
            <option value="verbal">Verbal</option><option value="written">Written</option></select></div>
          <Field label="Review or dispute evidence" name="note" maxLength={500} required />
        </div>
      </Write>}
      <h3 className="ai-form">Payment history</h3>
      {!payments.length && <p className="muted">No recorded payments or advances.</p>}
      <ul className="split-list">{payments.map((row) => <li key={row.id}>
        <strong>{money(row.amountCents)} · {row.kind}</strong><p>{row.reference ?? "Legacy reference unavailable"} · {dateLabel(row.paidAt)}</p>
        {row.voidedAt ? <p className="muted">Reversed · {row.voidReason}</p> :
          <details><summary>Correct payment record</summary>
            <Write path={`/payments/${row.id}/reverse`} payload={(form) => ({reason:value(form,"reason")})}
              label="Record reversal" saved={saved}><Field label="Reversal reason" name="reason" maxLength={500} required /></Write>
          </details>}
      </li>)}</ul>
      {current?.current && current.approvedAt && included && (statement.pendingCents ?? 0) > 0 && <Write
        key={`pay-${member}-${current.id}`} path={`/settlements/${current.id}/payments`} label="Record payment already made" saved={saved}
        payload={(form) => ({memberId: statement.memberId, kind:value(form,"kind"), method:value(form,"method"),
          amountCents:Math.round(Number(value(form,"amount"))*100), reference:value(form,"reference")})}>
        <div className="form-grid">
          <div className="field"><label htmlFor="payment-kind">Payment kind</label><select id="payment-kind" name="kind">
            <option value="payment">Payment</option><option value="advance">Advance</option></select></div>
          <div className="field"><label htmlFor="payment-method">Payment method</label><select id="payment-method" name="method">
            <option value="cash">Cash</option><option value="bank">Bank</option><option value="upi">UPI</option><option value="other">Other</option></select></div>
          <Field label="Amount (₹)" type="number" name="amount" min="0.01" max={String((statement.pendingCents ?? 0)/100)} step="0.01" required />
          <Field label="Unique payment reference" name="reference" maxLength={120} required />
        </div>
      </Write>}
    </>}
  </Card>;
}


function EarningsMetrics({ data, confirmedEmpty = false }: { data?: Earnings; confirmedEmpty?: boolean }) {
  const current = data?.revisions.find(revision => revision.current);
  const total = data?.statements.reduce((sum, statement) => sum + statement.eligibleCents, 0);
  const approved = current?.approvedAt
    ? current.statements.reduce((sum, statement) => sum + statement.eligibleCents, 0)
    : data ? 0 : undefined;
  const payments = data?.payments.filter(row => !row.voidedAt && row.kind === "payment")
    .reduce((sum, row) => sum + row.amountCents, 0);
  const amount = (cents?: number) => cents === undefined ? confirmedEmpty ? money(0) : undefined : money(cents);
  const eligible = data?.unsupported.length ? undefined : total;
  return <OverviewMetrics label="Earnings overview" items={[
    { label: "Total member earnings", value: amount(eligible), icon: Wallet },
    { label: "Pending group approval", value: amount(current?.approvedAt ? 0 : eligible), icon: Clock3 },
    { label: "Approved earnings", value: amount(approved), icon: CircleCheck },
    { label: "Payments recorded", value: amount(payments), icon: Banknote },
  ]} />;
}

function EarningsPlaceholder({ title, description, confirmedEmpty, sample, state }: {
  title?: string; description?: string; confirmedEmpty?: boolean; sample?: boolean; state?: ReactNode;
}) {
  const { t } = useLanguage();
  return <>
    <EarningsMetrics confirmedEmpty={confirmedEmpty} />
    <div className="feature-sections">
      {state && <Card>{state}</Card>}
      <Card><h2>{t("Individual member earnings")}</h2>
        {title && description ? <EmptyState icon={UsersRound} title={title} description={description}>
          <Link className="button button--outline" to="/work">{t("View work progress")}</Link>
        </EmptyState> : <p className="muted feature-note">Member statements are shown here when records are available.</p>}
        {sample && <p className="muted feature-note">{t("Saved earnings totals are unavailable in this workspace.")}</p>}
      </Card>
      <Card><h2>{t("Settlement history")}</h2>
        <EmptyState icon={ClipboardList} title="Review group settlements"
          description="Find member reviews, approval records and settlement revisions here." />
      </Card>
    </div>
  </>;
}

const emptyEarnings = {
  title: "No earnings recorded yet",
  description: "Member earnings will appear here once eligible production work is recorded and approved.",
};

function OrderEarnings({ order }: { order: string }) {
  const { t } = useLanguage();
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState("");
  const load = useCallback(() => { void revision; return earningsApi.load(order); }, [order, revision]);
  const {data, error} = useQuery(load, true);
  function saved() {
    setNotice("Saved.");
    setRevision((value) => value + 1);
  }
  if (error) return <EarningsPlaceholder state={<LoadError message={error} onRetry={() => setRevision(value => value + 1)} />} />;
  if (!data) return <EarningsPlaceholder state={<State kind="loading">Loading order earnings…</State>} />;
  if (!data.statements.length && !data.unsupported.length && !data.revisions.length && !data.payments.length) {
    return <EarningsPlaceholder {...emptyEarnings} confirmedEmpty />;
  }
  const current = data.revisions[0];
  const latestReviews = new Map(current?.reviews.map((row) => [row.memberId, row.status]));
  const agreed = current?.statements.filter((row) => latestReviews.get(row.memberId) === "agreed").length ?? 0;
  return <div className="order-form ai-form">
    {notice && <p className="confirmation-notice" role="status">{notice}</p>}
    <EarningsMetrics data={data} />
    <Card>
      <h2>Eligible work</h2>
      <dl className="quote-values">
        <div><dt>Eligible</dt><dd>{money(data.statements.reduce((sum, row) => sum + row.eligibleCents, 0))}</dd></div>
        <div><dt>Pending</dt><dd>{money(data.statements.reduce((sum, row) => sum + (row.pendingCents ?? 0), 0))}</dd></div>
        <div><dt>Members with eligible work</dt><dd>{data.statements.length}</dd></div>
      </dl>
      <p className="muted">Verified accepted unit work only. Estimates and unsupported pay methods are excluded.</p>
      {data.unsupported.length > 0 && <State kind="error">Some accepted work uses unsupported pay methods. Settlement is unavailable.</State>}
      {!data.statements.length && <State kind="empty">No eligible accepted unit work for this order.</State>}
      {(!current || !current.current) && !!data.statements.length && !data.unsupported.length &&
        <Write path={`/orders/${encodeURIComponent(order)}/settlements`} payload={() => ({})} label="Prepare earnings for review" saved={saved} />}
    </Card>
    <StatementView data={data} saved={saved} />
    <Card><h2>Group approval</h2>
      <ol className="review-steps" aria-label="Earnings steps">
        {["Calculate earnings", "Member checks earnings", "Resolve objections", "Group approval", "Record payment already made"].map((step, index) =>
          <li key={step} aria-current={index === (!current || !current.current ? 0 : current.approvedAt ? 4 :
            [...latestReviews.values()].includes("objected") ? 2 : agreed === current.statements.length ? 3 : 1) ? "step" : undefined}>{step}</li>)}
      </ol>
      {!current ? <p className="muted">Create a settlement revision to begin member review.</p> :
        <p className="muted">Revision {current.revision} · {current.current ? current.approvedAt ? "Approved" : `${agreed} of ${current.statements.length} assisted agreements` : "Outdated"}</p>}
      {current?.current && !current.approvedAt && agreed === current.statements.length &&
        <Write path={`/settlements/${current.id}/approve`} label="Record group approval" saved={saved}
          payload={(form) => ({meetingDate:value(form,"date"),attendance:Number(value(form,"attendance")),resolution:value(form,"resolution"),
            evidence:value(form,"evidence"),confirmed:form.get("confirmed")==="on"})}>
          <div className="form-grid">
            <Field label="Meeting date" type="date" name="date" required />
            <Field label="Attendance" type="number" name="attendance" min={String(data.policy.minimumAttendance)} required />
            <Field label="Resolution reference" name="resolution" maxLength={500} required />
            <Field label="Approval evidence" name="evidence" maxLength={500} required />
          </div>
          <label className="check-field"><input type="checkbox" name="confirmed" required />The group explicitly approved this revision.</label>
        </Write>}
      <h3 className="ai-form">{t("Settlement history")}</h3>
      {!data.revisions.length && <p className="muted">No settlement revisions recorded.</p>}
      <ul className="split-list">{data.revisions.map((row) => <li key={row.id}>
        <strong>Revision {row.revision}</strong><p>{row.approvedAt ? `Approved ${dateLabel(row.approvedAt)} by coordinator #${row.approvedBy}` : "Draft"}</p>
        {row.approval && <p>Meeting {dateLabel(row.approval.meetingDate)} · {row.approval.attendance} attended · {row.approval.resolution}</p>}
        {row.approval && <details><summary>Approval evidence</summary><p>{row.approval.evidence}</p></details>}
      </li>)}</ul>
    </Card>
  </div>;
}

function LiveEarnings() {
  const [refresh, setRefresh] = useState(0);
  const load = useCallback(() => { void refresh; return ordersApi.list(); }, [refresh]);
  const { data, error } = useQuery(load);
  const [params, setParams] = useSearchParams();
  const eligible = data?.filter(entry => !["draft", "cancelled", "checked"].includes(entry.status)) ?? [];
  const selected = eligible.find(entry => entry.id === validOrderContext(params.get("order")));
  if (error) return <EarningsPlaceholder state={<LoadError message={error} onRetry={() => setRefresh(value => value + 1)} />} />;
  if (!data) return <EarningsPlaceholder state={<State kind="loading">Loading orders…</State>} />;
  if (!eligible.length) return <EarningsPlaceholder {...emptyEarnings} confirmedEmpty={data.length === 0} />;
  return <>
    <Card className="earnings-order-picker"><div className="field"><label htmlFor="earnings-order">Order</label>
      <select id="earnings-order" value={selected?.id ?? ""} onChange={event => setParams(event.target.value ? { order: event.target.value } : {})}>
        <option value="">Choose an order</option>{eligible.map(entry =>
          <option key={entry.id} value={entry.id}>{displayOrderReference(entry.id)} · {entry.customer}</option>)}
      </select></div></Card>
    {selected ? <OrderEarnings key={selected.id} order={selected.id} />
      : <EarningsPlaceholder title="Choose an order" description="Select a confirmed order to see member earnings, group approval and recorded payments for that order." />}
  </>;
}

export default function EarningsPage() {
  const { t } = useLanguage();
  return <>
    <PageHeading title={t("Earnings")} description="Review member earnings, group approval and payments by order." />
    {isLive ? <LiveEarnings /> : <EarningsPlaceholder {...emptyEarnings} sample />}
  </>;
}
