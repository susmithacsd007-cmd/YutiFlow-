import { shgDateTimeToIso, toShgDateTimeInput } from "../api/dates";
import { useLanguage } from "../components/Language";
import { ClipboardCheck, ClipboardList, Clock3, Columns3, List, ListChecks } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { isLive, request, retryKey } from "../api/client";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { Button, Card, EmptyState, Field, LoadError, OverviewMetrics, PageHeading, State } from "../components/ui";
import { displayOrderReference, validOrderContext } from "../api/orderContext";
import { dateTimeLabel } from "../components/orderDisplay";
import ProductionPanel, { loadProduction } from "../components/ProductionPanel";
import { AssignmentBoard, type WorkAssignment } from "../components/AssignmentBoard";
import type { Order } from "../types/orders";

interface Window {
  id: number;
  memberId: number;
  memberName: string;
  startsAt: string;
  endsAt: string;
  status: string;
  freeHours: number;
}
interface Member { id: number; hasPhone: number }
interface Task { id: number; name: string; hoursPerUnit: number; setupHours: number; payMethod: string; payRate: number }

const loadWork = async () => {
  const [orders, windows, members, allocations] = await Promise.all([
    ordersApi.list(), request<Window[]>("/availability"), request<Member[]>("/members"), request<WorkAssignment[]>("/work"),
  ]);
  return { orders, windows, members, allocations };
};

function Review({ order, windows, members, reload }: { order: Order; windows: Window[]; members: Member[]; reload: () => void }) {
  const loadTasks = useCallback(() => request<Task[]>(`/orders/${encodeURIComponent(order.id)}/tasks`), [order.id]);
  const { data: tasks, error: taskError } = useQuery(loadTasks);
  const [taskId, setTaskId] = useState("");
  const [slotId, setSlotId] = useState("");
  const [quantity, setQuantity] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [handover, setHandover] = useState("");
  const [agreement, setAgreement] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef(retryKey());
  const slot = windows.find((entry) => String(entry.id) === slotId);
  const task = tasks?.find((entry) => String(entry.id) === taskId);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const input = {
        orderId: order.id, revision: order.revision, availabilityId: Number(slotId), taskId: Number(taskId),
        quantity: Number(quantity), startsAt: shgDateTimeToIso(start), endsAt: shgDateTimeToIso(end), agreement,
        handoverDueAt: handover ? shgDateTimeToIso(handover) : null,
      };
      await request("/work/allocations", input, key.current(input));
      reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save allocation.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    {taskError && <State kind="error">{taskError}</State>}
    {!taskError && !tasks && <State kind="loading">Loading eligible manufacturing tasks…</State>}
    {tasks?.length === 0 && <State kind="empty">No independently assignable task has a published unit or hourly pay rule.</State>}
    {!!tasks?.length && <form className="order-form" onSubmit={submit} aria-busy={busy}>
      <div className="form-grid">
        <div className="field"><label htmlFor="allocation-task">Manufacturing task</label>
          <select id="allocation-task" required value={taskId} onChange={(event) => setTaskId(event.target.value)}>
            <option value="">Select a task</option>
            {tasks.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </select></div>
        <div className="field"><label htmlFor="allocation-slot">Confirmed member window</label>
          <select id="allocation-slot" required value={slotId} onChange={(event) => {
            setSlotId(event.target.value);
            const selected = windows.find((entry) => String(entry.id) === event.target.value);
            setStart(selected ? toShgDateTimeInput(selected.startsAt) : "");
            setEnd("");
          }}>
            <option value="">Select a window</option>
            {windows.filter((entry) => entry.status === "confirmed" && entry.freeHours > 0).map((entry) => <option key={entry.id} value={entry.id}>
              {entry.memberName} · {dateTimeLabel(entry.startsAt)} · {entry.freeHours} h free{members.find((member) => member.id === entry.memberId)?.hasPhone === 0 ? " · no phone" : ""}
            </option>)}
          </select></div>
        <Field label="Quantity" type="number" min="1" step="1" required value={quantity} onChange={(event) => setQuantity(event.target.value)} />
        <Field label="Start (IST)" type="datetime-local" required value={start} min={slot && toShgDateTimeInput(slot.startsAt)} max={slot && toShgDateTimeInput(slot.endsAt)} onChange={(event) => setStart(event.target.value)} />
        <Field label="End (IST)" type="datetime-local" required value={end} min={start} max={slot && toShgDateTimeInput(slot.endsAt)} onChange={(event) => setEnd(event.target.value)} />
        <Field label="Handover deadline (optional, IST)" type="datetime-local" value={handover} min={end} onChange={(event) => setHandover(event.target.value)} />
        <Field label="Member agreement" required maxLength={500} value={agreement} onChange={(event) => setAgreement(event.target.value)} />
      </div>
      {task && <p className="muted">Published rate ₹{task.payRate} per {task.payMethod === "unit" ? "unit" : "hour"}. {quantity && `Estimated effort ${task.setupHours + task.hoursPerUnit * Number(quantity)} h.`}</p>}
      {error && <State kind="error">{error}</State>}
      <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save agreed allocation"}</Button>
    </form>}
  </>;
}


export default function Work() {
  const { t } = useLanguage();
  const [refresh, setRefresh] = useState(0);
  const [productionRefresh, setProductionRefresh] = useState(0);
  const [params, setParams] = useSearchParams();
  const orderId = validOrderContext(params.get("order"));
  const [assigning, setAssigning] = useState(Boolean(orderId));
  const [notice, setNotice] = useState("");
  const [view, setView] = useState<"list" | "board">("list");
  const [reviewId, setReviewId] = useState<number>();
  useEffect(() => {
    if (view !== "list" || reviewId === undefined) return;
    const row = document.getElementById(`assignment-${reviewId}`);
    row?.focus();
    setReviewId(undefined);
  }, [reviewId, view]);
  const query = useCallback(() => { void refresh; return isLive ? loadWork() : Promise.resolve(undefined); }, [refresh]);
  const productionQuery = useCallback(() => {
    void productionRefresh;
    return isLive ? loadProduction() : Promise.resolve(undefined);
  }, [productionRefresh]);
  const { data, error } = useQuery(query, true);
  const production = useQuery(productionQuery, true);
  const retryWork = () => setRefresh(value => value + 1);
  const retryProduction = () => setProductionRefresh(value => value + 1);
  const eligible = data?.orders.filter(order => ["confirmed", "in_production"].includes(order.status) && order.items.length === 1) ?? [];
  const order = eligible.find(entry => entry.id === orderId);
  const assigned = !error ? data?.allocations.filter(item => item.status !== "cancelled") : undefined;
  const inspections = !production.error
    ? production.data?.reduce((total, item) => total + item.pendingInspection + item.pendingReinspection, 0) : undefined;
  const canAssign = eligible.length > 0 && !error;

  return <>
    <PageHeading title={t("Work")} description="Assign tasks, track handovers and inspect completed work.">
      {canAssign ? <Button onClick={() => {
        setAssigning(true);
        if (!orderId && eligible.length === 1) setParams({ order: eligible[0].id });
        document.getElementById("work-allocation")?.scrollIntoView({ block: "nearest" });
      }}>{t("Assign work")}</Button> : <Link className="button button--outline" to="/orders">{t("View orders")}</Link>}
    </PageHeading>
    <OverviewMetrics label="Work overview" items={[
      { label: "Total assigned tasks", value: assigned?.length, icon: ClipboardList },
      { label: "Tasks in progress", value: assigned?.filter(item => item.status === "active").length, icon: Clock3 },
      { label: "Completed tasks", value: assigned?.filter(item => item.status === "completed").length, icon: ListChecks },
      { label: "Units awaiting quality inspection", value: inspections, icon: ClipboardCheck },
    ]} />
    <div className="feature-sections">
      <div id="work-allocation">
        <Card>
          <div className="spread assignment-heading">
            <h2>{t("Work allocation")}</h2>
            <div className="assignment-switch" role="group" aria-label="Assignment view">
              <Button className="button--outline" aria-pressed={view === "list"} onClick={() => setView("list")}><List size={17} aria-hidden="true" /> {t("List")}</Button>
              <Button className="button--outline" aria-pressed={view === "board"} onClick={() => setView("board")}><Columns3 size={17} aria-hidden="true" /> {t("Board")}</Button>
            </div>
          </div>
          {notice && <p className="confirmation-notice" role="status">{notice}</p>}
          {error ? <LoadError message={error} onRetry={() => { retryWork(); retryProduction(); }} /> : isLive && !data ? <State kind="loading">Loading work allocations…</State> :
            !data?.allocations.length ? <EmptyState icon={ClipboardList} title="No work assigned yet"
              description="Once an order is confirmed and work is allocated to members, their tasks and production progress will appear here.">
              {canAssign
                ? <Button className="button--outline" onClick={() => setAssigning(true)}>{t("Assign work")}</Button>
                : <Link className="button button--outline" to="/orders">{t("View orders")}</Link>}
            </EmptyState> : null}
          {!error && data && view === "board" && <AssignmentBoard assignments={data.allocations}
            progress={production.error ? [] : production.data ?? []}
            onReview={id => { setReviewId(id); setView("list"); }} />}
          {!error && view === "list" && Boolean(data?.allocations.length) && <ul className="split-list">{data?.allocations.map(entry => <li key={entry.id} id={`assignment-${entry.id}`} tabIndex={-1}>
              <div className="spread"><strong>{entry.memberName} · {entry.task}</strong>
                <Link className="inline-link" to={`/orders/${entry.orderId}`}>{displayOrderReference(entry.orderId)}</Link></div>
              <p>{entry.quantity} units · {entry.hours} h · {entry.status}</p>
              <p className="muted">{dateTimeLabel(entry.startsAt)} – {dateTimeLabel(entry.endsAt)}</p>
            </li>)}</ul>}
          {!isLive && <p className="muted feature-note">{t("This workspace shows the steps for assigning work. Saved work totals are unavailable here.")}</p>}
          {canAssign && (assigning || order) && data && <div className="allocation-editor">
            <h3>Assign a task</h3>
            <div className="field"><label htmlFor="allocation-order">Confirmed order</label>
              <select id="allocation-order" value={order?.id ?? ""} onChange={event => setParams(event.target.value ? { order: event.target.value } : {})}>
                <option value="">Select a confirmed order</option>
                {eligible.map(entry => <option key={entry.id} value={entry.id}>{displayOrderReference(entry.id)} · {entry.customer}</option>)}
              </select>
            </div>
            {order && <Review key={`${order.id}:${order.revision}`} order={order} windows={data.windows} members={data.members}
              reload={() => { setNotice("Allocation saved."); retryWork(); retryProduction(); }} />}
          </div>}
        </Card>
      </div>
      <div id="production-handover" tabIndex={-1}>
        <ProductionPanel data={production.data} error={production.error} sample={!isLive} onRefresh={retryProduction} />
      </div>
      <Card>
        <h2>{t("Quality inspection")}</h2>
        {production.error ? <p className="muted">Inspection records are unavailable. Retry the production section above.</p>
          : isLive && !production.data ? <State kind="loading">Loading inspection counts…</State>
          : inspections ? <EmptyState icon={ClipboardCheck} title={`${inspections} ${inspections === 1 ? "unit" : "units"} awaiting inspection`}
              description="Open the relevant assignment, choose Update work, then select the inspection stage.">
              <a className="button button--outline" href="#production-handover">Review production</a>
            </EmptyState>
          : <EmptyState icon={ClipboardCheck} title="Ready for incoming batches"
              description="Once a handover is recorded, batches that need a quality check will appear here." />}
      </Card>
    </div>
  </>;
}
