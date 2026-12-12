import { useEffect, useRef, useState, type FormEvent } from "react";
import { Camera, Mic, Plus, Sparkles } from "lucide-react";
import { retryKey } from "../api/client";
import { workspaceApi, type Lot, type Material, type StockAddition, type StockLine, type StockReview } from "../api/workspace";
import { useLanguage, type Language } from "../components/Language";
import { useDictation } from "../components/useDictation";
import { Button, Card, Field, PageHeading, State } from "../components/ui";

const ocrCodes: Record<Language, string> = {en: "eng", hi: "hin", te: "tel", mr: "mar", ta: "tam", gu: "guj", kn: "kan", or: "ori", bn: "ben"};
const blankLine = (): StockLine => ({name: "", quantity: "", unit: "kg", unit_cost: null});
const units = ["kg", "g", "l", "ml", "pcs", "pack", "m"];

async function readPhoto(file: File, language: Language) {
  if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 10 * 1024 * 1024) {
    throw new Error("Choose a JPG, PNG or WebP image under 10 MB.");
  }
  const bitmap = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 2400 / Math.max(bitmap.width, bitmap.height));
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) { bitmap.close(); throw new Error("Could not read the photo. Type the stock details instead."); }
  context.fillStyle = "white";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const { createWorker, OEM } = await import("tesseract.js");
  const base = (import.meta as ImportMeta & {env: {BASE_URL: string}}).env.BASE_URL;
  const assets = `${base}ocr`;
  const worker = await createWorker(language === "en" ? "eng" : [ocrCodes[language], "eng"], OEM.LSTM_ONLY, {
    workerPath: `${assets}/worker.min.js`,
    corePath: `${assets}/tesseract-core-lstm.wasm.js`,
    langPath: assets,
    workerBlobURL: false,
  });
  try {
    const {data} = await worker.recognize(canvas);
    return data.text.trim().slice(0, 3000);
  } finally { await worker.terminate(); }
}

export default function PostgresInventory() {
  const {t, language} = useLanguage();
  const [stock, setStock] = useState<{materials: Material[]; lots: Lot[]}>();
  const [readError, setReadError] = useState("");
  const [version, setVersion] = useState(0);
  const [text, setText] = useState("");
  const [lines, setLines] = useState<StockLine[]>([]);
  const [unresolved, setUnresolved] = useState<string[]>([]);
  const [review, setReview] = useState<{addition: StockAddition; result: StockReview}>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState<"photo" | "suggest" | "review" | "confirm" | null>(null);
  const photo = useRef<HTMLInputElement>(null);
  const confirmKey = useRef(retryKey());
  const dictation = useDictation(`${language}-IN`, value => {
    const phrase = value.trim();
    if (!phrase) return;
    setText(previous => `${previous}${previous && !previous.endsWith("\n") ? "\n" : ""}${phrase}`.slice(0, 3000));
  }, {continuous: true});
  const number = new Intl.NumberFormat(`${language}-IN`, { maximumFractionDigits: 4 });
  const money = new Intl.NumberFormat(`${language}-IN`, { style: "currency", currency: "INR", maximumFractionDigits: 4 });

  useEffect(() => {
    let active = true;
    setReadError("");
    Promise.all([workspaceApi.materials(), workspaceApi.lots()]).then(([materials, lots]) => {
      if (!active) return;
      setStock({materials, lots});
    }).catch((failure: Error) => { if (active) setReadError(failure.message); });
    return () => { active = false; };
  }, [version]);

  function update(index: number, change: Partial<StockLine>) {
    setLines(previous => previous.map((line, i) => i === index ? {...line, ...change} : line));
  }

  async function read(file: File) {
    setBusy("photo"); setError(""); setNotice("");
    try {
      const transcript = await readPhoto(file, language);
      if (!transcript) throw new Error("Could not find text in the photo. Type the stock details instead.");
      setText(transcript);
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : "";
      setError(message.startsWith("Choose a JPG") || message.startsWith("Could not find text") ? message : "Could not read the photo. Type the stock details instead.");
    } finally { setBusy(null); }
  }

  async function suggestItems() {
    setBusy("suggest"); setError(""); setNotice("");
    try {
      const result = await workspaceApi.suggest(text, language);
      setUnresolved(result.unresolved);
      if (result.items.length) setLines(result.items.map(item => ({...item, unit_cost: null})));
      else setError("No stock items were found. Include the item name, number and unit, or add an item manually.");
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not prepare inventory suggestions."); }
    finally { setBusy(null); }
  }

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || dictation.listening) return;
    setBusy("review"); setNotice(""); setError("");
    const addition = {items: lines.map(line => ({...line, name: line.name.trim()}))};
    try { setReview({addition, result: await workspaceApi.review(addition)}); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Could not review this stock addition."); }
    finally { setBusy(null); }
  }

  async function confirm() {
    if (!review || busy) return;
    setBusy("confirm"); setError("");
    try {
      const confirmation = {...review.addition, fingerprint: review.result.fingerprint};
      await workspaceApi.confirm(confirmation, confirmKey.current(confirmation));
      setNotice("Inventory updated."); setReview(undefined); setLines([]); setText(""); setUnresolved([]);
      confirmKey.current = retryKey();
      setVersion(value => value + 1);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Could not save inventory."); }
    finally { setBusy(null); }
  }

  return <div className="workspace-home">
    <PageHeading title="Inventory"/>
    {readError && <State kind="error"><p>{t(readError)}</p><Button onClick={() => setVersion(value => value + 1)}>Try again</Button></State>}
    {!stock && !readError && <State kind="loading">Loading inventory…</State>}
    {notice && <p role="status" className="confirmation-notice">{t(notice)}</p>}
    {stock && <div className="inventory-columns"><Card>
      <h2>{t("Add stock with Yukti AI")}</h2>
      {!review && <>
        <p>{t("Speak, type, or take a photo of a list, label or receipt. Check the text before preparing the items.")}</p>
        <div className="inventory-tools">
          {dictation.supported && <Button className="button--outline" aria-pressed={dictation.listening} disabled={Boolean(busy)} onClick={dictation.toggle}><Mic size={17} aria-hidden="true"/>{t(dictation.listening ? "Stop listening" : "Use microphone")}</Button>}
          <Button className="button--outline" disabled={Boolean(busy) || dictation.listening} onClick={() => photo.current?.click()}><Camera size={17} aria-hidden="true"/>{t(busy === "photo" ? "Reading photo…" : "Take or upload a photo")}</Button>
          <input disabled={Boolean(busy)} ref={photo} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={event => {
            const selected = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (selected && !busy) void read(selected);
          }}/>
        </div>
        {(!dictation.supported || dictation.failed) && <p className="muted">{t("Voice input is unavailable in this browser. You can type instead.")}</p>}
        <label className="field">{t("Editable stock text")}
          <textarea value={text} onChange={event => setText(event.target.value)} disabled={Boolean(busy)} rows={4} maxLength={3000}
            placeholder={t("Add 500 kg mango and 20 kg salt")}/>
        </label>
        <div className="inventory-tools">
          <Button disabled={!text.trim() || Boolean(busy) || dictation.listening} onClick={() => void suggestItems()}><Sparkles size={17} aria-hidden="true"/>{t(busy === "suggest" ? "Preparing items…" : "Prepare items")}</Button>
        </div>
        {unresolved.length > 0 && <div className="inventory-note"><p>{t("Check these lines and add any missing items below.")}</p><ul>{unresolved.map((line, index) => <li key={index}>{line}</li>)}</ul></div>}
        <form className="inventory-review-form" onSubmit={prepare}>
          <fieldset disabled={Boolean(busy)}>
            <legend>{t("Items to add")}</legend>
            {lines.map((line, index) => <div className="inventory-line" key={index}>
              <Field label="Item name" value={line.name} maxLength={160} required onChange={event => update(index, {name: event.target.value})}/>
              <Field label="Quantity" value={line.quantity} type="number" step="0.0001" min="0.0001" max="9999999999.9999" required onChange={event => update(index, {quantity: event.target.value})}/>
              <label className="field">{t("Unit")}<input value={line.unit} list="inventory-units" maxLength={30} required onChange={event => update(index, {unit: event.target.value})}/></label>
              <Field label="Cost per unit (optional)" value={line.unit_cost ?? ""} type="number" min="0" max="99999999.9999" step="0.0001" onChange={event => update(index, {unit_cost: event.target.value || null})}/>
              <Button className="button--outline" onClick={() => setLines(previous => previous.filter((_, i) => i !== index))}>Remove</Button>
            </div>)}
            <datalist id="inventory-units">{units.map(unit => <option key={unit} value={unit}/>)}</datalist>
            <div className="inventory-tools">
              <Button className="button--outline" disabled={lines.length >= 25} onClick={() => setLines(previous => [...previous, blankLine()])}><Plus size={17} aria-hidden="true"/>{t("Add item manually")}</Button>
              <Button disabled={!lines.length || dictation.listening} type="submit">{busy === "review" ? "Preparing review…" : "Review stock addition"}</Button>
            </div>
          </fieldset>
        </form>
      </>}
      {review && <div className="stock-confirmation">
        <h3>{t("Confirm stock addition")}</h3>
        <div className="inventory-table-scroll"><table className="inventory-table">
          <thead><tr><th scope="col">{t("Item name")}</th><th scope="col">{t("Quantity")}</th><th scope="col">{t("Total cost")}</th></tr></thead>
          <tbody>{review.result.items.map((item, index) => <tr key={index}>
            <th scope="row">{item.name}</th><td>{number.format(Number(item.quantity))} {item.unit}</td>
            <td>{item.total_cost === null ? t("Cost unknown") : money.format(Number(item.total_cost))}</td>
          </tr>)}</tbody>
        </table></div>
        <div className="inventory-tools"><Button className="button--outline" disabled={Boolean(busy)} onClick={() => {setReview(undefined); setError("");}}>Edit items</Button>
          <Button disabled={Boolean(busy)} onClick={() => void confirm()}>{busy === "confirm" ? "Adding stock…" : "Confirm and add to inventory"}</Button></div>
      </div>}
      {error && <State kind="error">{error}</State>}
    </Card>
    <Card><h2>{t("Stock on hand")}</h2>
      {stock.materials.some(material => !material.archived_at) ? <ul className="split-list inventory-balances">
        {stock.materials.filter(material => !material.archived_at).map(material => {
          const balance = stock.lots.filter(lot => lot.material_id === material.id && lot.status === "verified" && (!lot.expires_at || Date.parse(lot.expires_at) > Date.now()))
            .reduce((sum, lot) => sum + Number(lot.balance), 0);
          return <li key={material.id}><strong>{material.name}</strong><span>{number.format(balance)} {material.stock_unit}</span></li>;
        })}</ul> : <p>{t("No stock has been added yet.")}</p>}
    </Card></div>}
  </div>;
}
