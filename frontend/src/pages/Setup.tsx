import { shgDateTimeToIso as dateTime } from "../api/dates";
import { StatusIndicator } from "../components/StatusIndicator";
import { useLanguage } from "../components/Language";
import { useCallback, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, isLive, request, retryKey } from "../api/client";
import { setupApi, type SetupData, type SetupMember } from "../api/setup";
import { useQuery } from "../api/useQuery";
import { Button, Card, Field, PageHeading, State } from "../components/ui";
import { dateLabel, dateTimeLabel } from "../components/orderDisplay";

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

function MemberSetup({ data, saved }: { data: SetupData; saved: Saved }) {
  return <div className="order-form">
    <Card><details className="setup-disclosure" open={!data.members.length}>
      <summary>Add a member</summary><p className="muted">A phone or account is optional.</p><MemberForm saved={saved} />
    </details></Card>
    <Card><h2>Member list</h2>
      {!data.members.length && <State kind="empty">No members saved yet.</State>}
      <ul className="split-list">{data.members.map((member) => <li key={member.id}>
        <div className="spread"><strong>#{member.id} · {member.name}</strong><StatusIndicator tone={member.active ? "safe" : "pending"}>{member.active ? "Active" : "Deactivated"}</StatusIndicator></div>
        <p className="muted">{member.workMode ?? "Where they work unset"} · {member.phone ? "Phone on file" : "No phone"}{member.skills.length ? ` · ${member.skills.join(", ")}` : ""}</p>
        {member.active && <details className="ai-form"><summary>Edit, schedule or deactivate {member.name}</summary>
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
    <Card><details className="setup-disclosure" open={!data.materials.length}><summary>Add a material</summary>
      <WriteForm action="materials" saved={saved} label="Add material"
      payload={(form) => ({ name: value(form, "name"), category: value(form, "category"), unit: value(form, "unit") })}>
      <div className="form-grid"><Field label="Material name" name="name" required /><Field label="Category" name="category" required />
        <Field label="Stock unit" name="unit" placeholder="e.g. kg, m or jar" required /></div>
    </WriteForm></details></Card>
    <Card><h2>Material inventory</h2>
      {!data.materials.length && <State kind="empty">No materials saved yet.</State>}
      <ul className="split-list">{data.materials.map((material) => {
        const available = Math.max(0, Number(material.physical) - Number(material.reserved));
        return <li key={material.id}><div className="spread"><strong>{material.name}</strong>
          <StatusIndicator tone={available ? "safe" : "warning"}>{available ? `${available} ${material.unit} free now` : "No free stock"}</StatusIndicator>
        </div>
          <p>{material.physical} {material.unit} on hand · {material.reserved} reserved for orders</p>
          <p className="muted">{material.incoming} {material.unit} expected{material.eta ? ` · ${dateLabel(material.eta)}` : ""}</p>
        </li>;
      })}</ul>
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

function ProductSetup({ data, saved }: { data: SetupData; saved: Saved }) {
  const [product, setProduct] = useState("");
  const [variant, setVariant] = useState("");
  const [setId, setSetId] = useState("");
  const fields = data.attributeSets.find((entry) => String(entry.id) === setId)?.keys ?? [];
  return <div className="order-form">
    <Card><h2>Add a product</h2>
      <WriteForm action="products" label="Add product" saved={saved} payload={(form) => ({ name: value(form, "name"), category: value(form, "category") })}>
        <div className="form-grid"><Field label="Product name" name="name" required /><Field label="Product category" name="category" required /></div>
      </WriteForm></Card>
    <Card><h2>Product options</h2>
      <WriteForm action="attributes" label="Save product options" saved={saved} payload={(form) => ({ name: value(form, "name"), keys: csv(value(form, "keys")) })}>
        <div className="form-grid"><Field label="Option group name" name="name" required /><Field label="Options (comma-separated)" name="keys" placeholder="size, colour, spice level" required /></div>
      </WriteForm></Card>
    <Card><h2>Product types and production methods</h2><p className="muted">A saved production method is used for future orders. Earlier orders and their agreed pay stay the same.</p>
      <div className="field ai-form"><label htmlFor="setup-product">Product to configure</label><select id="setup-product" value={product} onChange={(event) => { setProduct(event.target.value); setVariant(""); }}>
        <option value="">Select a product</option>{data.products.map((entry) => <option key={entry.id} value={entry.id}>{entry.name} · {entry.category}</option>)}
      </select></div>
      {product && <WriteForm key={product} action={`products/${product}/variants`} label="Add product type" saved={saved} payload={(form) => ({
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
      {product && <div className="field ai-form"><label htmlFor="setup-variant">Product type to make</label><select id="setup-variant" value={variant} onChange={(event) => setVariant(event.target.value)}>
        <option value="">Select a variant</option>
        {data.variants.filter((entry) => String(entry.productId) === product).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
      </select></div>}
      {variant && <>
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

function LiveSetup() {
  const { t } = useLanguage();
  const [params, setParams] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState("");
  const load = useCallback(() => { void revision; return setupApi.load(); }, [revision]);
  const { data, error } = useQuery(load, true);
  const section = params.get("section") ?? (!data?.members.some((member) => member.active) ? "members" : !data.materials.length ? "materials" : "products");
  const availabilityView = section === "members" && params.get("view") === "availability";
  const activeMembers = data?.members.filter(member => member.active) ?? [];
  const now = Date.now();
  const awaiting = activeMembers.filter(member => !member.windows.some(window =>
    window.status === "confirmed" && Date.parse(window.endsAt) >= now));
  function saved() {
    setParams(availabilityView ? { section, view: "availability" } : { section }, { replace: true });
    setNotice("Saved.");
    setRevision((last) => last + 1);
  }
  return <>
    <PageHeading title={t(section === "members" ? "Members" : section === "materials" ? "Materials and inventory" : "Products and pay")}
      description={section === "members" ? "Add members and update when they can work."
        : section === "materials" ? "Check stock, expected deliveries and materials issued to members."
        : "Manage products, production methods and agreed rates."} />
    <nav aria-label="Setup sections" className="actions setup-sections">
      {[["members", "Members"], ["products", "Products and pay"], ["materials", "Materials"]].map(([key, label]) =>
        <Button key={key} aria-pressed={section === key} className={section === key ? "" : "button--outline"}
          onClick={() => { setParams({ section: key }); setNotice(""); }}>{t(label)}</Button>)}
      <Link className="inline-link" to="/">Back to Home</Link>
      {section === "members" && <Link className="inline-link" to={availabilityView ? "/setup?section=members" : "/setup?section=members&view=availability"}>
        {availabilityView ? "Show all members" : "Review availability"}
      </Link>}
    </nav>
    {notice && <p className="confirmation-notice ai-form" role="status">{notice}</p>}
    <div className="ai-form">
      {error ? <State kind="error">{error}</State> : !data ? <State kind="loading">Loading saved SHG setup…</State> :
        section === "members" ? <>
          {availabilityView && <Card><h2>Member availability</h2>
            <p>{activeMembers.length - awaiting.length} of {activeMembers.length} have confirmed availability.</p>
            <p>{awaiting.length} awaiting confirmation.</p>
          </Card>}
          {availabilityView && !awaiting.length ? <p className="muted">No members awaiting confirmation.</p> :
            <MemberSetup data={availabilityView ? { ...data, members: awaiting } : data} saved={saved} />}
        </> :
        section === "materials" ? <MaterialSetup data={data} saved={saved} /> : <ProductSetup data={data} saved={saved} />}
    </div>
  </>;
}

export default function Setup() {
  return isLive ? <LiveSetup /> : <>
    <PageHeading title="SHG setup" />
    <State kind="empty">Connect the workspace to manage members, materials and products.</State>
  </>;
}
