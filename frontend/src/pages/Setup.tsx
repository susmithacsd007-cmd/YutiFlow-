import { Boxes, Package, UsersRound } from "lucide-react";
import { ordersApi, sampleCost } from "../api/orders";
import { variants as sampleVariants, materials as sampleMaterials } from "../mocks/orders";
import { StatTiles } from "../components/StatTiles";
import { displayOrderReference } from "../api/orderContext";
import type { WorkspaceContext } from "../components/Layout";
import type { Dashboard, MaterialAvailability } from "../types/orders";
import { daysUntil, shgDateTimeToIso as dateTime } from "../api/dates";
import { StatusIndicator } from "../components/StatusIndicator";
import { useLanguage } from "../components/Language";
import { useCallback, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useOutletContext, useSearchParams } from "react-router-dom";
import { ApiError, isLive, request, retryKey } from "../api/client";
import { setupApi, type SetupData, type SetupMember } from "../api/setup";
import { useQuery } from "../api/useQuery";
import { Button, Card, EmptyState, Field, LoadError, PageHeading, State } from "../components/ui";
import { dateLabel, dateTimeLabel, money } from "../components/orderDisplay";

type Saved = () => void;
const value = (data: FormData, key: string) => String(data.get(key) ?? "").trim();
const number = (data: FormData, key: string) => Number(value(data, key));
const csv = (text: string) => text.split(",").map((item) => item.trim()).filter(Boolean);
const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Select({ label, name, children, initial }: { label: string; name: string; children: ReactNode; initial?: string }) {
  const id = useId();
  return <div className="field"><label htmlFor={id}>{label}</label><select id={id} name={name} required defaultValue={initial ?? ""}>{children}</select></div>;
}

function WriteForm({ action, payload, label, saved, children }: {
  action: string; payload: (data: FormData) => unknown; label: string; saved: Saved; children?: ReactNode;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const key = useRef(retryKey());
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const form = event.currentTarget;
      const body = payload(new FormData(form));
      if (action.startsWith("/")) await request(action, body, key.current(body));
      else await setupApi.save(action, body, key.current(body));
      key.current = retryKey();
      form.reset();
      saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }
  return <form className="order-form ai-form" onSubmit={submit}>
    {children}
    {error && <State kind="error">{error}</State>}
    <Button type="submit" disabled={busy}>{busy ? "Saving…" : label}</Button>
  </form>;
}

function MemberForm({ member, saved }: { member?: SetupMember; saved: Saved }) {
  return <WriteForm action={member ? `members/${member.id}` : "members"} label={member ? "Save member changes" : "Add member"} saved={saved}
    payload={(data) => ({ name: value(data, "name"), phone: value(data, "phone") || null, workMode: value(data, "mode"), skills: csv(value(data, "skills")) })}>
    <div className="form-grid">
      <Field label="Member name" name="name" required maxLength={120} defaultValue={member?.name} />
      <Field label="Phone (optional)" name="phone" type="tel" maxLength={32} defaultValue={member?.phone ?? ""} />
      <Select label="Where they work" name="mode" initial={member?.workMode ?? "home"}>
        <option value="home">Home-based</option><option value="centre">Centre-based</option><option value="hybrid">Hybrid</option>
      </Select>
      <Field label="Skills (comma-separated)" name="skills" defaultValue={member?.skills.join(", ")} />
    </div>
  </WriteForm>;
}

function MemberSetup({ data, saved, writable }: { data: SetupData; saved: Saved; writable: boolean }) {
  const { t } = useLanguage();
  const [params] = useSearchParams();
  const filter = params.get("view") ?? "all";
  const [query, setQuery] = useState("");
  const active = data.members.filter(member => member.active);
  const confirmed = active.filter(member => hasConfirmedWindow(member));
  const home = active.filter(member => member.workMode === "home");
  const shown = ({confirmed, pending: active.filter(member => !hasConfirmedWindow(member)), home} as Record<string, SetupMember[]>)[filter] ?? data.members;
  const visible = shown.filter(member => [member.name, ...member.skills].some(text => text.toLowerCase().includes(query.trim().toLowerCase())));
  return <div className="order-form">
    <StatTiles compact metrics={[
      {label:"Registered members", value:String(data.members.length), detail:"Member directory", to:"/members"},
      {label:"Availability confirmed", value:String(confirmed.length), detail:"Current or upcoming confirmed windows", to:"?view=confirmed"},
      {label:"Awaiting confirmation", value:String(active.length - confirmed.length), detail:"Active members without confirmed windows", to:"?view=pending"},
      {label:"Home-based members", value:String(home.length), detail:"Active home-based members", to:"?view=home"},
    ]} />
    <Card><h2>{t("Member availability")}</h2>
      {active.length ? <div className="management-meter"><meter min={0} max={active.length} value={confirmed.length} aria-label={t("Availability confirmed")} /><span>{confirmed.length} / {active.length} {t("Confirmed")}</span></div> :
        <p className="muted">{t("No active members to report.")}</p>}
      <MemberWork members={data.members} />
    </Card>
    {writable && <Card><details id="add-member" className="setup-disclosure" open={!data.members.length || undefined}>
      <summary>{t("Add a member")}</summary><p className="muted">{t("A phone or account is optional.")}</p><MemberForm saved={saved} />
    </details></Card>}
    <Card><h2>{t("Member directory")}</h2>
      <nav className="mono-segments" aria-label={t("Filter members")}>
        {[["all","All"],["confirmed","Confirmed"],["pending","Awaiting confirmation"],["home","Home-based"]].map(([id,label]) =>
          <Link key={id} to={id === "all" ? "/members" : `?view=${id}`} aria-current={filter === id ? "page" : undefined}>{t(label)}</Link>)}
      </nav>
      <Field label="Search members or skills" type="search" value={query} onChange={event => setQuery(event.target.value)} />
      {!visible.length && <EmptyState title={data.members.length ? "No matching members" : "No members saved yet."}
        description={data.members.length ? "Try a different name, skill or filter." : "Add a member to start recording skills and availability."}>
        {writable && !data.members.length && <Button onClick={() => openForm("add-member")}>Add a member</Button>}
      </EmptyState>}
      <ul className="split-list">{visible.map((member) => <li key={member.id}>
        <div className="spread"><strong>#{member.id} · {member.name}</strong><StatusIndicator tone={member.active ? "safe" : "pending"}>{member.active ? "Active" : "Deactivated"}</StatusIndicator></div>
        <p className="muted">{member.workMode ?? "Where they work unset"} · {member.phone ? "Phone on file" : "No phone"}{member.skills.length ? ` · ${member.skills.join(", ")}` : ""}</p>
        {member.active && <StatusIndicator tone={hasConfirmedWindow(member) ? "safe" : "pending"}>{hasConfirmedWindow(member) ? t("Confirmed") : t("Awaiting confirmation")}</StatusIndicator>}
        {member.active && writable && <details className="ai-form"><summary>Edit, schedule or deactivate {member.name}</summary>
          <MemberForm member={member} saved={saved} />
          <WriteForm action={`members/${member.id}/default-schedule`} label="Save default schedule" saved={saved}
            payload={(form) => ({ days: form.getAll("days").map(Number), startsAt: value(form, "start"), endsAt: value(form, "end") })}>
            <fieldset className="item-fields"><legend>Default schedule (IST)</legend>
              <div className="actions">{weekdays.map((day, index) => <label key={day} className="actions">
                <input type="checkbox" name="days" value={index} defaultChecked={member.schedule?.days.includes(index)} />{day}
              </label>)}</div>
              <div className="form-grid"><Field label="Default start" type="time" name="start" required defaultValue={member.schedule?.startsAt} />
                <Field label="Default end" type="time" name="end" required defaultValue={member.schedule?.endsAt} /></div>
              <p className="muted">A default is a reference. Save dated availability to make capacity usable.</p>
            </fieldset>
          </WriteForm>
          <WriteForm action={`members/${member.id}/availability`} label="Record capacity window" saved={saved}
            payload={(form) => ({ startsAt: dateTime(value(form, "start")), endsAt: dateTime(value(form, "end")), hours: number(form, "hours"), status: value(form, "status"), source: value(form, "source") })}>
            <fieldset className="item-fields"><legend>Dated capacity</legend><div className="form-grid">
              <Field label="Window start (IST)" type="datetime-local" name="start" required /><Field label="Window end (IST)" type="datetime-local" name="end" required />
              <Field label="Available work hours" type="number" name="hours" min="0.01" max="24" step="0.01" required />
              <Select label="Capacity status" name="status" initial="proposed"><option value="proposed">Estimated</option><option value="confirmed">Confirmed</option></Select>
              <Field label="Confirmation or estimate source" name="source" required maxLength={120} />
            </div></fieldset>
          </WriteForm>
          {member.windows.length > 0 && <ul className="split-list">{member.windows.map((window) => <li key={window.id}>
            {dateTimeLabel(window.startsAt)} – {dateTimeLabel(window.endsAt)} · {window.hours} h · {window.status}
            {window.source && ` · ${window.source}`}
            {window.status !== "cancelled" && <WriteForm action={`members/${member.id}/availability/${window.id}/cancel`}
              payload={() => ({})} saved={saved} label="Cancel window as exception" />}
          </li>)}</ul>}
          <WriteForm action={`members/${member.id}/deactivate`} payload={() => ({})} saved={saved} label="Deactivate member">
            <p className="muted">The member’s historical records remain visible.</p>
          </WriteForm>
        </details>}
      </li>)}</ul>
    </Card>
  </div>;
}

interface InventoryView {
  lots: {id: number; materialId: number; name: string; unit: string; balance: number; held: number}[];
  reservations: {id: number; orderId: string; materialId: number; remaining: number}[];
}
interface WorkAllocation { id: number; orderId: string; memberName: string; task: string }

async function loadCustody() {
  try {
    return await Promise.all([request<InventoryView>("/inventory"), request<WorkAllocation[]>("/work")]);
  } catch (error) {
    if (error instanceof ApiError && error.status === 503 && error.message.startsWith("Open a Stage 10")) return null;
    throw error;
  }
}

function InventoryOperations({ data, saved }: { data: SetupData; saved: Saved }) {
  const { t } = useLanguage();
  const [revision, setRevision] = useState(0);
  const query = useCallback(() => { void revision; return loadCustody(); }, [revision]);
  const { data: info, error } = useQuery(query, true);
  const refresh = () => { saved(); setRevision((value) => value + 1); };
  if (error) return <State kind="error">{error}</State>;
  if (info === undefined) return <State kind="loading">Loading stock controls…</State>;
  if (!info) return null;
  const [inventory, work] = info;
  return <Card>
    <h2>Stock operations</h2>
    <p className="muted">Issues and returns change custody. Consumption reduces verified stock once.</p>
    <ul className="split-list">{inventory.lots.map((lot) => <li key={lot.id}>
      Lot #{lot.id} · {lot.name} · {lot.balance} {lot.unit} verified · {lot.held} issued and unconsumed
    </li>)}</ul>
    <h3>{t("Material reservations")}</h3>
    {inventory.reservations.length ? <ul className="split-list">{inventory.reservations.map(reservation => {
      const material = data.materials.find(row => Number(row.id) === reservation.materialId);
      return <li key={reservation.id}><Link className="inline-link" to={`/orders/${encodeURIComponent(reservation.orderId)}`}>{displayOrderReference(reservation.orderId)}</Link>
        {" · "}{material?.name ?? t("Material")} · {reservation.remaining} {material?.unit} {t("Reserved")}</li>;
    })}</ul> : <p className="muted">{t("No material reservations.")}</p>}
    <details className="ai-form"><summary>Record unexpected physical receipt</summary>
      <WriteForm action="/inventory/unexpected" label="Verify unexpected receipt" saved={refresh}
        payload={(form) => ({materialId:number(form,"material"),quantity:value(form,"quantity"),supplier:value(form,"supplier"),unitCost:value(form,"cost")})}>
        <div className="form-grid">
          <Select label="Received material" name="material"><option value="">Select material</option>
            {data.materials.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.unit})</option>)}</Select>
          <Field label="Physical quantity" name="quantity" type="number" min="0.001" step="0.001" required />
          <Field label="Supplier or origin" name="supplier" required maxLength={500} />
          <Field label="Unit cost (₹)" name="cost" type="number" min="0" step="0.001" required />
        </div>
      </WriteForm>
    </details>
    {inventory.lots.map((lot) => <details key={lot.id} className="ai-form"><summary>Correct lot #{lot.id} · {lot.name}</summary>
      <WriteForm action={`/inventory/lots/${lot.id}/correct`} label="Record stock correction" saved={refresh}
        payload={(form) => ({delta:value(form,"delta"),reason:value(form,"reason")})}>
        <div className="form-grid"><Field label="Quantity change" name="delta" type="number" step="0.001" required />
          <Field label="Correction reason" name="reason" maxLength={500} required /></div>
      </WriteForm>
    </details>)}
    {work.filter((allocation) => inventory.reservations.some((r) => r.orderId === allocation.orderId)).map((allocation) =>
      <details className="ai-form" key={allocation.id}><summary>Materials for assignment #{allocation.id} · {allocation.memberName}</summary>
        <WriteForm action={`/inventory/allocations/${allocation.id}`} label="Save material update" saved={refresh}
          payload={(form) => ({action:value(form,"operation"),lotId:number(form,"lot"),reservationId:number(form,"reservation"),quantity:value(form,"quantity")})}>
          <div className="form-grid">
            <Select label="Operation" name="operation" initial="issue"><option value="issue">Give materials to a member</option><option value="return">Receive unused materials</option><option value="consume">Record material usage</option></Select>
            <Select label="Order material reservation" name="reservation"><option value="">Select reservation</option>
              {inventory.reservations.filter((r) => r.orderId === allocation.orderId).map((r) => <option key={r.id} value={r.id}>
                #{r.id} · {data.materials.find((m) => Number(m.id) === r.materialId)?.name} · {r.remaining} remaining
              </option>)}</Select>
            <Select label="Physical lot" name="lot"><option value="">Select lot</option>
              {inventory.lots.map((lot) => <option key={lot.id} value={lot.id}>#{lot.id} · {lot.name} ({lot.unit})</option>)}</Select>
            <Field label="Custody quantity" name="quantity" type="number" min="0.001" step="0.001" required />
          </div>
        </WriteForm>
      </details>)}
  </Card>;
}

const releaseReadiness = async () => {
  try { return await request<{ready: boolean}>("/readiness"); } catch (error) {
    if (error instanceof ApiError && [404, 503].includes(error.status)) return {ready: false};
    throw error;
  }
};
const expectedReceipts = () => request<{id: number; name: string; unit: string; quantity: number; eta: string}[]>("/materials/expected");

function MaterialSetup({ data, saved }: { data: SetupData; saved: Saved }) {
  const [receiptsVersion, setReceiptsVersion] = useState(0);
  const refresh = () => { saved(); setReceiptsVersion((value) => value + 1); };
  const {data: readiness} = useQuery(releaseReadiness);
  const loadReceipts = useCallback(() => { void receiptsVersion; return expectedReceipts(); }, [receiptsVersion]);
  const { data: receipts, error: receiptError } = useQuery(loadReceipts, true);
  return <div className="order-form">
    <Card><details id="add-material" className="setup-disclosure" open={!data.materials.length || undefined}><summary>Add a material</summary>
      <WriteForm action="materials" saved={saved} label="Add material"
      payload={(form) => ({ name: value(form, "name"), category: value(form, "category"), unit: value(form, "unit") })}>
      <div className="form-grid"><Field label="Material name" name="name" required /><Field label="Category" name="category" required />
        <Field label="Stock unit" name="unit" placeholder="e.g. kg, m or jar" required /></div>
    </WriteForm></details></Card>
    <Card>
      <h3 className="ai-form">Expected receipts</h3>
      {receiptError ? <State kind="error">{receiptError}</State> : !receipts ? <State kind="loading">Loading expected receipts…</State> :
        !receipts.length ? <p className="muted">No expected receipts.</p> :
        <ul className="split-list">{receipts.map((lot) => <li key={lot.id}>
          <p>{lot.name} · {lot.quantity} {lot.unit} · ETA {dateLabel(lot.eta)}</p>
          <WriteForm action={`/materials/expected/${lot.id}/receive`} payload={() => ({})}
            saved={refresh} label="Confirm full physical receipt">
            <p className="muted">Confirm only if this entire lot is physically present and verified.</p>
          </WriteForm>
          {readiness?.ready && <details className="ai-form"><summary>Record partial physical receipt</summary>
            <WriteForm action={`/inventory/expected/${lot.id}/receive`} saved={refresh} label="Verify received quantity"
              payload={(form) => ({quantity:value(form,"quantity")})}>
              <Field label="Verified quantity received" type="number" name="quantity" min="0.001" step="0.001" max={String(lot.quantity)} required />
            </WriteForm>
          </details>}
        </li>)}</ul>}
    </Card>
    {readiness?.ready && <InventoryOperations data={data} saved={saved} />}
  </div>;
}

function VersionForm({ data, variant, saved }: { data: SetupData; variant: number; saved: Saved }) {
  const [count, setCount] = useState(1);
  return <WriteForm action={`variants/${variant}/versions`} saved={saved} label="Save production draft" payload={(form) => ({
    unit: value(form, "unit"), targetMargin: number(form, "margin"), task: value(form, "task"),
    hoursPerUnit: number(form, "hours"), payMethod: value(form, "payMethod"), payRate: number(form, "pay"),
    bom: Array.from({ length: count }, (_, index) => ({
      materialId: number(form, `material-${index}`), quantity: number(form, `qty-${index}`), unitCost: number(form, `cost-${index}`),
    })),
  })}>
    <fieldset className="item-fields"><legend>Production steps and member pay</legend>
      <div className="form-grid">
        <Field label="Finished unit" name="unit" required /><Field label="Target margin (%)" name="margin" type="number" min="0" max="99.99" step="0.01" required />
        <Field label="Work step name" name="task" required /><Field label="Estimated hours per unit" name="hours" type="number" min="0.0001" step="0.0001" required />
        <Select label="Pay method" name="payMethod" initial="unit"><option value="unit">Per unit</option><option value="hour">Per hour</option></Select>
        <Field label="Pay rate (₹)" name="pay" type="number" min="0" step="0.01" required />
      </div>
    </fieldset>
    {Array.from({ length: count }, (_, index) => <fieldset className="item-fields" key={index}><legend>Materials needed {index + 1}</legend>
      <div className="form-grid">
        <Select label="Material and stock unit" name={`material-${index}`}><option value="">Select material</option>
          {data.materials.map((material) => <option key={material.id} value={material.id}>{material.name} ({material.unit})</option>)}
        </Select>
        <Field label="Quantity per finished unit" name={`qty-${index}`} type="number" min="0.0001" step="0.0001" required />
        <Field label="Cost per stock unit (₹)" name={`cost-${index}`} type="number" min="0" step="0.01" required />
      </div>
    </fieldset>)}
    <div className="actions"><Button disabled={count >= 20} className="button--outline" onClick={() => setCount(count + 1)}>Add material line</Button>
      {count > 1 && <Button className="button--outline" onClick={() => setCount(count - 1)}>Remove last line</Button>}</div>
  </WriteForm>;
}

function ProductSetup({ data, saved, tab }: { data: SetupData; saved: Saved; tab: string }) {
  const [product, setProduct] = useState("");
  const [variant, setVariant] = useState("");
  const [setId, setSetId] = useState("");
  const fields = data.attributeSets.find((entry) => String(entry.id) === setId)?.keys ?? [];
  return <div className="order-form">
    {tab === "products" && <Card><details id="add-product" className="setup-disclosure" open={!data.products.length || undefined}><summary>Add a product</summary>
      <WriteForm action="products" label="Add product" saved={saved} payload={(form) => ({ name: value(form, "name"), category: value(form, "category") })}>
        <div className="form-grid"><Field label="Product name" name="name" required /><Field label="Product category" name="category" required /></div>
      </WriteForm></details></Card>}
    {tab === "products" && <Card><h2>Product options</h2>
      <WriteForm action="attributes" label="Save product options" saved={saved} payload={(form) => ({ name: value(form, "name"), keys: csv(value(form, "keys")) })}>
        <div className="form-grid"><Field label="Option group name" name="name" required /><Field label="Options (comma-separated)" name="keys" placeholder="size, colour, spice level" required /></div>
      </WriteForm></Card>}
    <Card><h2>Product types and production methods</h2><p className="muted">A saved production method is used for future orders. Earlier orders and their agreed pay stay the same.</p>
      <div className="field ai-form"><label htmlFor="setup-product">Product to configure</label><select id="setup-product" value={product} onChange={(event) => { setProduct(event.target.value); setVariant(""); }}>
        <option value="">Select a product</option>{data.products.map((entry) => <option key={entry.id} value={entry.id}>{entry.name} · {entry.category}</option>)}
      </select></div>
      {tab === "products" && product && <WriteForm key={product} action={`products/${product}/variants`} label="Add product type" saved={saved} payload={(form) => ({
        name: value(form, "name"), sku: value(form, "sku") || null, attributeSetId: Number(setId) || null,
        attributes: Object.fromEntries(fields.map((field, index) => [field, value(form, `attr-${index}`)]).filter(([, text]) => text)),
      })}>
        <div className="form-grid"><Field label="Size, colour or type name" name="name" required /><Field label="SKU (optional)" name="sku" />
          <div className="field"><label htmlFor="setup-attributes">Saved product options</label><select id="setup-attributes" value={setId} onChange={(event) => setSetId(event.target.value)}>
            <option value="">None</option>{data.attributeSets.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </select></div>
          {fields.map((field, index) => <Field key={field} label={field} name={`attr-${index}`} />)}
        </div>
      </WriteForm>}
      {tab === "methods" && product && <div className="field ai-form"><label htmlFor="setup-variant">Product type to make</label><select id="setup-variant" value={variant} onChange={(event) => setVariant(event.target.value)}>
        <option value="">Select a variant</option>
        {data.variants.filter((entry) => String(entry.productId) === product).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
      </select></div>}
      {tab === "methods" && variant && <>
        <p className="muted ai-form">{Object.entries(data.variants.find((entry) => String(entry.id) === variant)?.attributes ?? {})
          .map(([name, entry]) => `${name}: ${typeof entry === "object" ? JSON.stringify(entry) : String(entry)}`).join(" · ")}</p>
        <ul className="split-list">{data.versions.filter((entry) => String(entry.variantId) === variant).map((entry) => <li key={entry.id}>
          <strong>Version {entry.versionNo} · {entry.unit} · {entry.status}</strong>
          {entry.tasks.map((task, index) => <p key={index}>{task.name}{task.hoursPerUnit != null && ` · ${task.hoursPerUnit} h/unit`}
            {task.payRate != null && ` · ₹${task.payRate} (${task.payMethod})`}</p>)}
          {entry.bom.map((line, index) => <p className="muted" key={index}>{line.name} · {line.quantity} {line.unit}/{line.basis} · ₹{line.unitCost}/{line.unit}</p>)}
          {entry.status === "draft" && <WriteForm action={`versions/${entry.id}/publish`} payload={() => ({})} saved={saved} label="Save for future orders" />}
        </li>)}</ul>
        {data.materials.length ? <VersionForm key={variant} data={data} variant={Number(variant)} saved={saved} /> :
          <p className="muted">Add a material before drafting this manufacturing version.</p>}
      </>}
    </Card>
  </div>;
}


const hasConfirmedWindow = (member: SetupMember) =>
  member.windows.some(window => window.status === "confirmed" && Date.parse(window.endsAt) > Date.now());

function openForm(id: string) {
  const form = document.getElementById(id);
  if (!(form instanceof HTMLDetailsElement)) return;
  form.open = true;
  form.querySelector("input")?.focus();
}

const loadWork = () => request<(WorkAllocation & { memberId?: number; hours?: number; status?: string })[]>("/work");

function MemberWork({ members }: { members: SetupMember[] }) {
  const { t } = useLanguage();
  const { data, error } = useQuery(loadWork);
  const maxHours = Math.max(1, ...(data ?? []).map(row => row.hours ?? 0));
  const joined = data?.filter(row => row.memberId != null && members.some(member => member.id === row.memberId));
  return <div className="ai-form">
    <h3>{t("Assigned work")}</h3>
    {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading assignments…</State> :
      !data.length ? <p>{t("No work assigned yet")}</p> :
      <ul className="split-list">{data.map(row => <li key={row.id}>
        <strong>{row.memberName}</strong>{" · "}{row.task}{row.hours != null && ` · ${row.hours} h`}{" · "}
        <Link className="inline-link" to={`/work?order=${encodeURIComponent(row.orderId)}`}>{displayOrderReference(row.orderId)}</Link>
        {row.hours != null && <div className="management-meter"><meter min={0} max={maxHours} value={row.hours} aria-label={`${row.task} · ${row.memberName} · ${t("Assigned hours")}`} /></div>}
      </li>)}</ul>}
    {joined && joined.length > 0 && <p>{t("Assignments linked to member records")}: {joined.length}</p>}
    <Link className="inline-link" to="/earnings">{t("View individual member earnings")}</Link>
  </div>;
}

function MaterialOverview({ materials, writable, alerts = [] }: { materials: MaterialAvailability[]; writable: boolean; alerts?: Dashboard["alerts"] }) {
  const { t, language } = useLanguage();
  const [params] = useSearchParams();
  const filter = params.get("view") ?? "all";
  const [search, setSearch] = useState("");
  const numberFormat = new Intl.NumberFormat(language + "-IN", { maximumFractionDigits: 3 });
  const amount = (value: number, unit: string) => `${numberFormat.format(value)} ${unit}`;
  const free = (material: MaterialAvailability) => Math.max(0, material.physical - material.reserved);
  const delayed = (material: MaterialAvailability) => material.incoming > 0 && !!material.eta && daysUntil(material.eta) < 0;
  const views = [
    {id:"all", label:"All", metric:"Tracked materials", predicate: (_material: MaterialAvailability) => true},
    {id:"low", label:"No free stock", metric:"No free stock", predicate: (material: MaterialAvailability) => free(material) === 0},
    {id:"incoming", label:"Incoming", metric:"Incoming deliveries", predicate: (material: MaterialAvailability) => material.incoming > 0},
    {id:"delayed", label:"Delayed", metric:"Delayed deliveries", predicate: delayed},
  ];
  const selected = views.find(view => view.id === filter) ?? views[0];
  const visible = materials.filter(selected.predicate).filter(material =>
    material.name.toLowerCase().includes(search.trim().toLowerCase()));
  return <>
    <StatTiles compact metrics={views.map(view => ({
      label:view.metric, value:numberFormat.format(materials.filter(view.predicate).length),
      detail:view.id === "all" ? "Material inventory" : view.label, to:`/materials?view=${view.id}`,
    }))} />
    {materials.length > 0 && <Card><h2>{t("Stock overview")}</h2>
      <ul className="split-list">{materials.map(material => <li key={material.id}>
        <strong>{material.name}</strong>
        <div className="management-meter">
          <meter min={0} max={Math.max(free(material) + Number(material.reserved), 0.001)} value={free(material)}
            aria-label={`${material.name} · ${t("Free stock")}`} />
          <span>{amount(free(material), material.unit)} {t("Free stock")} · {amount(material.reserved, material.unit)} {t("Reserved")}</span>
        </div>
      </li>)}</ul>
    </Card>}
    <Card><h2>{t("Material inventory")}</h2>
      <nav className="mono-segments" aria-label={t("Filter materials")}>{views.map(view =>
        <Link key={view.id} to={`?view=${view.id}`} aria-current={selected.id === view.id ? "page" : undefined}>{t(view.label)}</Link>)}</nav>
      <Field label="Search materials" type="search" value={search} onChange={event => setSearch(event.target.value)} />
      {visible.length ? <div className="mono-table-frame ai-form"><table className="mono-order-table" role="table">
        <thead role="rowgroup"><tr role="row">{["Material","Free stock","Reserved","Incoming","Arrival","Status"].map(label =>
          <th role="columnheader" key={label} scope="col">{t(label)}</th>)}</tr></thead>
        <tbody role="rowgroup">{visible.map(row => <tr role="row" key={row.id}>
          <th role="rowheader" scope="row" data-label={t("Material")}>{row.name}</th>
          <td role="cell" data-label={t("Free stock")}>{amount(free(row), row.unit)}</td>
          <td role="cell" data-label={t("Reserved")}>{amount(row.reserved, row.unit)}</td>
          <td role="cell" data-label={t("Incoming")}>{amount(row.incoming, row.unit)}</td>
          <td role="cell" data-label={t("Arrival")}>{row.eta ? dateLabel(row.eta, language + "-IN") : "—"}</td>
          <td role="cell" data-label={t("Status")}>
            {delayed(row) && <StatusIndicator tone="warning">{t("Delayed delivery")}</StatusIndicator>}
            <StatusIndicator tone={free(row) > 0 ? "safe" : "warning"}>{t(free(row) > 0 ? "In stock" : "No free stock")}</StatusIndicator>
          </td>
        </tr>)}</tbody>
      </table></div> : <EmptyState title={materials.length ? "No matching materials" : "No materials saved yet."}
        description={materials.length ? "Try another search or filter." : "Add a material to begin tracking stock."}>
        {writable && !materials.length && <Button onClick={() => openForm("add-material")}>Add a material</Button>}
      </EmptyState>}
    </Card>
    {alerts.some(alert => alert.orderId && alert.message?.code === "fabric_delivery_window") && <Card>
      <h2>{t("Affected orders")}</h2>
      <ul className="split-list">{alerts.filter(alert => alert.orderId && alert.message?.code === "fabric_delivery_window").map((alert, index) =>
        <li key={`${alert.orderId}-${index}`}>
          <StatusIndicator tone="warning">{t("Material delivery risk")}</StatusIndicator>{" "}
          <Link className="inline-link" to={`/orders/${encodeURIComponent(alert.orderId!)}`}>{displayOrderReference(alert.orderId!)}</Link>
        </li>)}</ul>
    </Card>}
  </>;
}

const productTabs = [["products","Products"], ["methods","Production Methods"], ["rates","Pay Rates"]] as const;

function ProductsOverview({ data, saved, writable }: { data: SetupData; saved: Saved; writable: boolean }) {
  const { t } = useLanguage();
  const [params] = useSearchParams();
  const tab = productTabs.find(([id]) => id === params.get("tab"))?.[0] ?? "products";
  const versionName = (version: SetupData["versions"][number]) => data.variants.find(variant => variant.id === version.variantId)?.name
    ?? data.products.find(product => product.id === version.productId)?.name;
  const rates = data.versions.flatMap(version => version.tasks.filter(task => task.payRate != null).map(task => ({version, task})));
  return <div className="management-stack">
    <StatTiles compact metrics={[
      {label:"Products",value:String(data.products.length),detail:"Product catalogue",to:"/products"},
      {label:"Product variants",value:String(data.variants.length),detail:"Saved options",to:"/products"},
      {label:"Production Methods",value:String(data.versions.length),detail:"Saved methods",to:"?tab=methods"},
    ]} />
    <nav className="mono-segments" aria-label={t("Product management")}>{productTabs.map(([id,label]) =>
      <Link key={id} to={`?tab=${id}`} aria-current={tab === id ? "page" : undefined}>{t(label)}</Link>)}</nav>
    {tab === "products" && (data.products.length ? <div className="management-grid">{data.products.map(product => <Card key={product.id}>
      <h2>{product.name}</h2><p className="muted">{product.category}</p>
      <ul className="split-list">{data.variants.filter(variant => variant.productId === product.id).map(variant => <li key={variant.id}>
        <strong>{variant.name}</strong>{variant.sku && <p>{variant.sku}</p>}
        <p className="muted">{Object.entries(variant.attributes ?? {}).map(([name, value]) => `${name}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`).join(" · ")}</p>
      </li>)}</ul>
      <Link className="inline-link" to="?tab=methods">{t("View production methods")}</Link>
    </Card>)}</div> : <Card><EmptyState title="No products saved yet." description="Add a product, then configure its options and production method.">
      {writable && <Button onClick={() => openForm("add-product")}>Add a product</Button>}
    </EmptyState></Card>)}
    {tab === "methods" && <Card><h2>{t("Production Methods")}</h2>
      {data.versions.length ? <ul className="split-list">{data.versions.map(version => <li key={version.id}>
        <strong>{versionName(version)} · {t("Version")} {version.versionNo} · {t(version.status)}</strong>
        {version.bom.map((line, index) => <p key={index}>{line.name} · {line.quantity} {line.unit}/{line.basis} · {money(Math.round(line.unitCost * 100))}/{line.unit}</p>)}
        {version.tasks.map((task, index) => <p key={index}>{task.name}{task.hoursPerUnit != null && ` · ${task.hoursPerUnit} h/${version.unit}`}</p>)}
      </li>)}</ul> : <p>{t("No production methods saved yet.")}</p>}
      <div className="ai-form"><h3>{t("Cost and fair selling price")}</h3>
        <p>{t("Evaluate an order to see its verified cost breakdown and recommended price floor.")}</p>
        <Link className="button button--outline" to="/orders/new">{t("New order")}</Link>
      </div>
    </Card>}
    {tab === "rates" && <Card><h2>{t("Configured pay rates")}</h2>
      {rates.length ? <ul className="split-list">{rates.map(({version,task},index) => <li key={`${version.id}-${index}`}>
        <strong>{task.name}</strong><p>{versionName(version)} · {t("Version")} {version.versionNo}</p>
        <p>{money(Math.round(Number(task.payRate) * 100))} · {task.payMethod === "hour" ? t("Per hour") : task.payMethod === "unit" ? t("Per unit") : task.payMethod}</p>
      </li>)}</ul> : <p>{t("No configured pay rates available.")}</p>}
      <Link className="inline-link" to="?tab=methods">{t("View production methods")}</Link>
    </Card>}
    {writable && tab !== "rates" && <ProductSetup key={tab} data={data} saved={saved} tab={tab} />}
  </div>;
}

function SampleProducts() {
  const { t } = useLanguage();
  const [params] = useSearchParams();
  const tab = productTabs.find(([id]) => id === params.get("tab"))?.[0] ?? "products";
  return <div className="management-stack">
    <nav className="mono-segments" aria-label={t("Product management")}>{productTabs.map(([id,label]) =>
      <Link key={id} to={`?tab=${id}`} aria-current={tab === id ? "page" : undefined}>{t(label)}</Link>)}</nav>
    {tab === "rates" ? <Card><EmptyState title="No configured pay rates available."
      description="Sample labour costs do not include individual task or hourly pay configurations.">
      <Link className="button button--outline" to="?tab=methods">{t("View production methods")}</Link>
    </EmptyState></Card> : <div className="management-grid">{sampleVariants.map(variant => <Card key={variant.id}>
      <h2>{variant.label}</h2>
      {tab === "products" ? <Link className="inline-link" to="?tab=methods">{t("View production methods")}</Link> :
        <ul className="split-list">{variant.versions.map(version => {
          const costs = sampleCost(version);
          const material = sampleMaterials.find(entry => entry.id === version.materialId);
          return <li key={version.id}><strong>{version.label} · {version.unit}</strong>
            {material && <p>{material.name} · {version.materialPerUnit} {material.unit}/{version.unit}</p>}
            <dl className="management-facts">{[
              ["Materials", costs.materialCents], ["Labour cost", costs.labourCents], ["Other costs", costs.overheadCents],
              ["Production cost", costs.costCents], ["Recommended price floor", costs.floorCents],
            ].map(([label, amount]) => <div key={label}><dt>{t(String(label))}</dt><dd>{money(Number(amount))}</dd></div>)}</dl>
          </li>;
        })}</ul>}
    </Card>)}</div>}
  </div>;
}

type Section = "members" | "materials" | "products";

const headings = {
  members: {title:"Members", description:"Manage member skills, schedules and availability.", icon:UsersRound, action:"Add a member", form:"add-member"},
  materials: {title:"Materials", description:"Track stock, reservations and incoming supplies.", icon:Boxes, action:"Add a material", form:"add-material"},
  products: {title:"Products & Pay Rates", description:"Manage product variants, production methods and configured pay.", icon:Package, action:"Add a product", form:"add-product"},
};

const readDatabase = () => request<{ database?: string }>("/health");

function LiveManagement({ section }: { section: Section }) {
  const { t } = useLanguage();
  const {dashboard} = useOutletContext<WorkspaceContext>();
  const [params] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState("");
  const load = useCallback(() => { void revision; return setupApi.load(); }, [revision]);
  const { data, error } = useQuery(load, true);
  const { data: database } = useQuery(readDatabase);
  const writable = database?.database === "sqlite";
  const reload = () => setRevision(last => last + 1);
  function saved() { setNotice("Saved."); reload(); }
  const page = headings[section];
  return <div className="management-stack">
    <PageHeading title={page.title} description={page.description}>
      {data && writable && (section !== "products" || !params.get("tab") || params.get("tab") === "products") &&
        <Button onClick={() => openForm(page.form)}>{page.action}</Button>}
    </PageHeading>
    {notice && <p role="status">{t(notice)}</p>}
    {error ? <LoadError message={error} onRetry={reload} /> : !data ? <State kind="loading">Loading management records…</State> : <>
      {!writable && <p className="muted">{t("Editing is unavailable on this connection.")}</p>}
      {section === "members" ? <MemberSetup data={data} saved={saved} writable={writable} /> :
        section === "materials" ? <>
          <MaterialOverview materials={data.materials} writable={writable} alerts={dashboard.data?.alerts} />
          {writable && <MaterialSetup data={data} saved={saved} />}
        </> : <ProductsOverview data={data} saved={saved} writable={writable} />}
    </>}
  </div>;
}

function SampleManagement({ section }: { section: Section }) {
  const { t } = useLanguage();
  const { dashboard } = useOutletContext<WorkspaceContext>();
  const [revision, setRevision] = useState(0);
  const loadDashboard = useCallback(() => { void revision; return ordersApi.dashboard(); }, [revision]);
  const result = useQuery(loadDashboard, true);
  const data = result.data ?? dashboard.data;
  const page = headings[section];
  return <div className="management-stack">
    <PageHeading title={page.title} description={page.description} />
    {section === "products" ? <SampleProducts /> :
      result.error ? <LoadError message={result.error} onRetry={() => setRevision(value => value + 1)} /> :
        !data ? <State kind="loading">Loading management records…</State> :
          section === "materials" ? <>
            <MaterialOverview materials={data.materials} writable={false} alerts={data.alerts} />
            <Card><h2>{t("Material reservations")}</h2><p>{t("Sample stock includes reserved totals. Order-level reservation records require a connected workspace.")}</p></Card>
          </> : <>
            <StatTiles compact metrics={[
              {label:"Registered members",value:String(data.registeredMembers),detail:"Synthetic data",to:"/members"},
              {label:"Availability confirmed",value:String(data.confirmedMembers),detail:"Synthetic data",to:"/work"},
              {label:"Awaiting confirmation",detail:"Not available",to:"/work"},
              {label:"Home-based members",detail:"Not available",to:"/work"},
            ]} />
            <Card><h2>{t("Member availability")}</h2>
              {data.registeredMembers > 0 && <div className="management-meter"><meter min={0} max={data.registeredMembers} value={data.confirmedMembers}
                aria-label={t("Availability confirmed")} /><span>{data.confirmedMembers} / {data.registeredMembers} {t("Confirmed")}</span></div>}
            </Card>
            <Card><EmptyState title="Member directory unavailable in sample mode" description="The sample dashboard provides totals only. Connect a workspace to manage individual members.">
              <Link className="button button--outline" to="/work">{t("View work")}</Link>
            </EmptyState></Card>
          </>}
  </div>;
}

export default function Setup({ section }: { section?: Section }) {
  const [params] = useSearchParams();
  if (!section) {
    const legacy = params.get("section");
    const destination = legacy === "materials" || legacy === "products" ? legacy : "members";
    return <Navigate replace to={`/${destination}${params.get("view") === "availability" ? "?view=pending" : ""}`} />;
  }
  return isLive ? <LiveManagement key={section} section={section} /> : <SampleManagement key={section} section={section} />;
}
