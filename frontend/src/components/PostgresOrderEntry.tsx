import { ArrowLeft, Mic, Sparkles, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { request, retryKey } from "../api/client";
import { money, type Options, type Order } from "../api/workflow";
import { useLanguage } from "./Language";
import { Button, Card, Field, State } from "./ui";
import { useDictation } from "./useDictation";
import OrderRecipe from "./OrderRecipe";

type Item = {description: string; version_id: number | null; quantity: number | null; unit_label: string | null;
  package_count: number | null; package_label: string | null; units_per_package: number | null;
  grams_per_unit: string | null; total_grams: string | null; calculated_grams: string | null;
  unit_price: string | null; total: string | null; issues: string[]};
type Suggestion = {buyer: string | null; delivery_date: string | null; delivery_time: string | null;
  delivery_location: string | null; delivery_terms: string | null; items: Item[]; questions: string[]};
type Preview = {revenue: string; cost: string | null; profit: string | null; verdict: string; stock_status: string; missing: string[]; binding: string[];
  stock: {name: string; unit: string; required: string; available: string | null; remaining: string | null; shortage: string | null}[]};
type Stage = "describe" | "choose" | "details";
const initialFields = {buyer: "", contact: "", version: "", quantity: "", price: "", date: "", time: "", destination: "", terms: ""};

function planningNotes(preview: Preview) {
  const notes = new Set<string>();
  for (const issue of [...preview.missing, ...preview.binding]) {
    if (issue === "no_verified_whole_stage_schedule") notes.add("No confirmed work schedule found");
    else if (issue === "verified_opening_cash") notes.add("The group’s available cash needs verification.");
    else if (issue === "cash_before_unverified_receipts") notes.add("Available cash is below the estimated production cost.");
    else if (issue === "minimum_stage_elapsed_time") notes.add("Production cannot finish by the requested deadline.");
    else if (issue.endsWith(".pricing")) notes.add("Pricing needs more information.");
    else if (issue.endsWith(".equipment_capacity")) notes.add("Equipment availability needs verification.");
    else if (issue.endsWith(".reconciled_balance")) notes.add("Stock availability needs verification");
    else if (!issue.endsWith(".coverage") && issue !== "lot_quantity_precision_or_coverage") notes.add(issue.replaceAll("_", " "));
  }
  return [...notes];
}

function OrderItemSummary({item, showPrice = false}: {item: Item; showPrice?: boolean}) {
  const {t, language} = useLanguage();
  const number = new Intl.NumberFormat(`${language}-IN`, {maximumFractionDigits: 4});
  const packing = item.package_count && item.units_per_package
    ? `${number.format(item.package_count)} ${item.package_label ?? t("packages")} × ${number.format(item.units_per_package)}` : null;
  const quantity = item.quantity === null ? t("Quantity needs review") : `${number.format(item.quantity)} ${item.unit_label ?? t("units")}`;
  return <>
    <strong>{item.description}</strong>
    <p>{packing && `${packing} · `}{quantity}
      {item.grams_per_unit && ` · ${number.format(Number(item.grams_per_unit))} g ${t("per unit")}`}
      {item.calculated_grams && ` · ${number.format(Number(item.calculated_grams) / 1000)} kg ${t("calculated total")}`}
      {item.total_grams && ` · ${number.format(Number(item.total_grams) / 1000)} kg ${t("stated total")}`}</p>
    {showPrice && item.unit_price !== null && <p>{t("Offered unit price (₹)")} {money(item.unit_price, language)}
      {item.total !== null && ` · ${t("Order value")} ${money(item.total, language)}`}</p>}
    {item.issues.length > 0 && <ul>{item.issues.map(issue => <li key={issue}>{t(issue)}</li>)}</ul>}
  </>;
}

export default function PostgresOrderEntry({options, reload}: {options: Options; reload: () => void}) {
  const {t, language} = useLanguage();
  const navigate = useNavigate();
  const [transcript, setTranscript] = useState("");
  const [stage, setStage] = useState<Stage>("describe");
  const [proposal, setProposal] = useState<Suggestion>();
  const [selectedItem, setSelectedItem] = useState<Item>();
  const [fields, setFields] = useState(initialFields);
  const [location, setLocation] = useState(String(options.locations.find(l => l.name === "Main stockroom")?.id ?? options.locations[0]?.id ?? ""));
  const [busy, setBusy] = useState<"suggest" | "check" | "save">();
  const [error, setError] = useState<{action: NonNullable<typeof busy>; text: string}>();
  const [preview, setPreview] = useState<Preview>();
  const [recipeOpen, setRecipeOpen] = useState(false);
  const [recipeSaving, setRecipeSaving] = useState(false);
  const keys = useRef(retryKey());
  const locked = useRef(false);
  const stageHeading = useRef<HTMLHeadingElement>(null);
  const estimateHeading = useRef<HTMLHeadingElement>(null);
  const previousStage = useRef<Stage>("describe");
  const recipeDialog = useRef<HTMLDialogElement>(null);
  const recipeTitle = useId();
  const number = new Intl.NumberFormat(`${language}-IN`, {maximumFractionDigits: 4});
  const currency = (amount: string) => money(amount, language);
  const notes = preview ? planningNotes(preview) : [];
  const dictation = useDictation(`${language}-IN`, phrase => {
    setTranscript(previous => [previous, phrase.trim()].filter(Boolean).join(" ").slice(0, 3000));
    setProposal(undefined);
  }, {continuous: true});

  useEffect(() => {
    if (stage !== previousStage.current) stageHeading.current?.focus();
    previousStage.current = stage;
  }, [stage]);
  useEffect(() => { if (preview) estimateHeading.current?.focus(); }, [preview]);

  function edit(key: keyof typeof initialFields, value: string) {
    setFields(previous => ({...previous, [key]: value}));
    setPreview(undefined);
  }

  async function perform(action: NonNullable<typeof busy>, run: () => Promise<void>) {
    if (locked.current || dictation.listening) return;
    locked.current = true; setBusy(action); setError(undefined);
    try { await run(); }
    catch (failure) { setError({action, text: failure instanceof Error ? failure.message : "Could not prepare this order."}); }
    finally { locked.current = false; setBusy(undefined); }
  }

  function planningInput() {
    const product = options.catalogue.find(row => row.version_id === Number(fields.version));
    const quantity = Number(fields.quantity);
    const validPrice = /^(?:\d{1,10}(?:\.\d{1,2})?|\.\d{1,2})$/.test(fields.price);
    if (!product || !location || !Number.isInteger(quantity) || quantity < 1 || quantity > 100000 || !validPrice || !fields.date || !fields.time) {
      throw new Error("Choose a recipe and enter the quantity, unit price, date and time to check the order.");
    }
    return {deadline: new Date(`${fields.date}T${fields.time}`).toISOString(), stock_location_id: Number(location),
      items: [{variant_id: product.variant_id, version_id: product.version_id, quantity, offered_price: fields.price}]};
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void perform("save", async () => {
      const payload = {...planningInput(), buyer: fields.buyer, contact: fields.contact.trim() || null,
        delivery_location: fields.destination, delivery_terms: fields.terms};
      const order = await request<Order>("/planned-orders", payload, keys.current(payload));
      navigate(`/orders/${order.id}`);
    });
  }

  function apply(result: Suggestion, item: Item) {
    setFields(previous => ({...previous,
      buyer: result.buyer ?? previous.buyer,
      version: item.version_id ? String(item.version_id) : "",
      quantity: item.quantity === null ? "" : String(item.quantity),
      price: item.unit_price ?? "",
      date: result.delivery_date ?? previous.date,
      time: result.delivery_time?.slice(0, 5) ?? previous.time,
      destination: result.delivery_location ?? previous.destination,
      terms: result.delivery_terms ?? previous.terms,
    }));
    setSelectedItem(item);
    setPreview(undefined);
    setStage("details");
  }

  function prepareOrder() {
    void perform("suggest", async () => {
      setProposal(undefined);
      const result = await request<Suggestion>("/order-intake/suggest", {transcript, language}, undefined, "POST", 23000);
      setProposal(result);
      if (result.items.length === 1) apply(result, result.items[0]);
      else if (result.items.length > 1) setStage("choose");
    });
  }

  function openRecipe() {
    recipeDialog.current?.showModal();
    setRecipeOpen(true);
  }

  return <Card className="new-order-card">
    {stage === "describe" && <>
      <div className="new-order-toolbar">
        <h2 ref={stageHeading} tabIndex={-1}>{t("Describe the order to Yukti AI")}</h2>
        {dictation.supported && <Button className="button--outline new-order-mic" aria-pressed={dictation.listening} disabled={Boolean(busy)} onClick={dictation.toggle}><Mic size={17} aria-hidden="true"/>{t(dictation.listening ? "Stop listening" : "Use microphone")}</Button>}
      </div>
      <p className="muted">{t("Type an order, paste the buyer’s email, or dictate the details.")}</p>
      {(!dictation.supported || dictation.failed) && <p className="muted">{t("Voice input is unavailable in this browser. You can type instead.")}</p>}
      <label className="field new-order-transcript"><span className="sr-only">{t("Editable order text")}</span><textarea rows={4} maxLength={3000} value={transcript} disabled={Boolean(busy)}
        placeholder={t("50 cartons of mango pickle, 10 jars per carton, 200 g per jar, ₹80 per jar")}
        onChange={event => {setTranscript(event.target.value); setProposal(undefined); setError(undefined);}}/></label>
      {error?.action === "suggest" && <State kind="error">{error.text}</State>}
      {proposal?.items.length === 0 && <State kind="empty">
        {t("Enter the product and quantity, then try again or enter the order manually.")}
        {proposal.questions.length > 0 && <ul>{proposal.questions.map((question, index) => <li key={index}>{question}</li>)}</ul>}
      </State>}
      <div className="new-order-actions">
        <Button disabled={!transcript.trim() || Boolean(busy) || dictation.listening} onClick={prepareOrder}>
          <Sparkles size={17} aria-hidden="true"/>{t(busy === "suggest" ? "Preparing order…" : "Prepare order")}</Button>
        <Button className="button--outline" disabled={Boolean(busy) || dictation.listening} onClick={() => {
          setSelectedItem(undefined); setError(undefined); setStage("details");
        }}>Enter order manually</Button>
      </div>
    </>}
    {stage === "choose" && proposal && <>
      <div className="new-order-toolbar">
        <h2 ref={stageHeading} tabIndex={-1}>{t("Choose an item for this order")}</h2>
        <Button className="button--outline new-order-back" onClick={() => setStage("describe")}><ArrowLeft size={17} aria-hidden="true"/>{t("Edit order text")}</Button>
      </div>
      <p className="muted">{t("Save each product as a separate draft.")}</p>
      <div className="new-order-picks">{proposal.items.map((item, index) =>
        <section className="new-order-summary" key={index}>
          <OrderItemSummary item={item} showPrice/>
          <Button className="button--outline" onClick={() => apply(proposal, item)}>Use this item in the draft</Button>
        </section>)}
      </div>
    </>}
    {stage === "details" && <>
      <div className="new-order-toolbar">
        <h2 ref={stageHeading} tabIndex={-1}>{t(selectedItem ? "Review order" : "Order details")}</h2>
        <Button className="button--outline new-order-back" disabled={Boolean(busy)} onClick={() => {
          setError(undefined); setStage(selectedItem && proposal && proposal.items.length > 1 ? "choose" : "describe");
        }}><ArrowLeft size={17} aria-hidden="true"/>{t(selectedItem && proposal && proposal.items.length > 1 ? "Back to items" : transcript ? "Edit order text" : "Use voice or text")}</Button>
      </div>
      {selectedItem && <div className="new-order-summary">
        <span className="new-order-source">{t("From your order text")}</span>
        <OrderItemSummary item={selectedItem}/>
        {proposal?.questions.length ? <ul>{proposal.questions.map((question, index) => <li key={index}>{question}</li>)}</ul> : null}
      </div>}
      {!options.locations.length && <State kind="empty">Add inventory or complete the group setup to use your stockroom.</State>}
      <form className="workflow-action new-order-form" onSubmit={save}>
        <fieldset disabled={Boolean(busy) || dictation.listening}>
          <div className="new-order-toolbar new-order-field-heading">
            <h3>{t("Product and price")}</h3>
            <Button className="button--outline new-order-recipe" onClick={openRecipe}>Set up recipe</Button>
          </div>
          <div className="new-order-fields">
            <label className="field new-order-wide">{t("Product and production method")}<select required value={fields.version} onChange={e => edit("version", e.target.value)}><option value="" disabled>{t(options.catalogue.length ? "Choose a product" : "Set up a recipe to choose a product")}</option>
              {options.catalogue.map(p => <option key={p.version_id} value={p.version_id}>{p.product} · {p.variant} · {p.finished_unit} · {t("Version {number}", {number: p.version_no})}</option>)}</select></label>
            <Field label="Quantity" type="number" min="1" max="100000" step="1" required value={fields.quantity} onChange={e => edit("quantity", e.target.value)}/>
            <Field label="Buyer’s offered price per unit (₹)" type="number" min="0" max="9999999999.99" step="0.01" required value={fields.price} onChange={e => edit("price", e.target.value)}/>
            {options.locations.length > 1 && <label className="field new-order-wide">{t("Stock location")}<select required value={location} onChange={e => {setLocation(e.target.value); setPreview(undefined);}}>
              {options.locations.map(l => <option key={l.id} value={l.id}>{l.name === "Main stockroom" ? t("Main stockroom") : l.name}</option>)}</select></label>}
          </div>
          <div className="new-order-field-heading"><h3>{t("Buyer and delivery")}</h3></div>
          <div className="new-order-fields">
            <Field label="Buyer" required maxLength={200} value={fields.buyer} onChange={e => edit("buyer", e.target.value)}/>
            <Field label="Buyer contact (optional)" maxLength={200} value={fields.contact} onChange={e => edit("contact", e.target.value)}/>
            <Field label="Delivery date" type="date" required value={fields.date} onChange={e => edit("date", e.target.value)}/>
            <Field label="Delivery time (your local time)" type="time" required value={fields.time} onChange={e => edit("time", e.target.value)}/>
            <Field label="Delivery destination" maxLength={200} required value={fields.destination} onChange={e => edit("destination", e.target.value)}/>
            <Field label="Delivery terms" maxLength={200} required value={fields.terms} onChange={e => edit("terms", e.target.value)}/>
          </div>
          <div className="new-order-actions">
            <Button className={preview ? "button--outline" : ""} disabled={!options.catalogue.length || !options.locations.length} onClick={() => void perform("check", async () => {
              setPreview(undefined); setPreview(await request<Preview>("/order-intake/preview", planningInput()));
            })}>{busy === "check" ? "Checking order…" : "Check stock and price"}</Button>
            <Button className={preview ? "" : "button--outline"} disabled={!options.catalogue.length || !options.locations.length} type="submit">{busy === "save" ? "Saving…" : "Save draft"}</Button>
          </div>
        </fieldset>
      </form>
      {error && error.action !== "suggest" && <State kind="error">{error.text}</State>}
      {preview && <section className="new-order-estimate" aria-live="polite">
        <h3 ref={estimateHeading} tabIndex={-1}>{t("Order estimate")}</h3>
        <dl className="quote-values">
          <div><dt>{t("Order value")}</dt><dd>{currency(preview.revenue)}</dd></div>
          <div><dt>{t("Estimated total cost")}</dt><dd>{preview.cost === null ? t("Unavailable") : currency(preview.cost)}</dd></div>
          <div><dt>{t("Estimated profit or loss")}</dt><dd>{preview.profit === null ? t("Unavailable") : currency(preview.profit)}</dd></div>
        </dl>
        <h3>{t(preview.verdict.replaceAll("_", " "))}</h3>
        <p><strong>{t(preview.stock_status)}</strong></p>
        {notes.length > 0 && <ul>{notes.map(note => <li key={note}>{t(note)}</li>)}</ul>}
        {preview.stock.length > 0 && <div className="inventory-table-scroll"><table className="inventory-table">
          <thead><tr>{["Ingredient or material", "Required", "Available for order", "Stock after order", "Shortage"].map(label => <th key={label} scope="col">{t(label)}</th>)}</tr></thead>
          <tbody>{preview.stock.map(line => <tr key={line.name}><th scope="row">{line.name}</th>{[line.required, line.available, line.remaining, line.shortage].map((amount, index) =>
            <td key={index}>{amount === null ? t("Unavailable") : `${number.format(Number(amount))} ${line.unit}`}</td>)}</tr>)}</tbody>
        </table></div>}
      </section>}
    </>}
    <dialog className="order-recipe-dialog" ref={recipeDialog} aria-labelledby={recipeTitle}
      onClose={() => setRecipeOpen(false)} onCancel={event => {if (recipeSaving) event.preventDefault();}}>
      <div className="new-order-toolbar">
        <h2 id={recipeTitle}>{t("Set up a production recipe")}</h2>
        <Button className="button--outline icon-button" aria-label="Close" disabled={recipeSaving} onClick={() => recipeDialog.current?.close()}><X size={18} aria-hidden="true"/></Button>
      </div>
      {recipeOpen && <OrderRecipe onSaving={setRecipeSaving} onPublished={() => {
        recipeDialog.current?.close();
        reload();
      }}/>}
    </dialog>
  </Card>;
}
