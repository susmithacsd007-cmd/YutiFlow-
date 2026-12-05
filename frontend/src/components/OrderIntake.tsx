import { Mail, Mic, SquarePen } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { getOrderIntakeAdapter } from "../api/orderIntake";
import type { IntakeProposal } from "../types/orderIntake";
import type { Variant } from "../types/orders";
import { Button, Card, State } from "./ui";
import { useLanguage } from "./Language";
import { useDictation } from "./useDictation";

const entries = [
  { mode: "manual", label: "Manual Entry", Icon: SquarePen },
  { mode: "email", label: "Import from Email", Icon: Mail },
  { mode: "voice", label: "Voice Entry", Icon: Mic },
] as const;
const maxSourceLength = 6000;

export function validateProposal(proposal: IntakeProposal, catalog: Variant[]): IntakeProposal {
  const questions = new Set(proposal.questions);
  const customer = proposal.customer?.trim();
  const deadline = proposal.deadline;
  const validDate = deadline && /^\d{4}-\d{2}-\d{2}$/.test(deadline)
    && Number.isFinite(Date.parse(deadline)) && new Date(deadline).toISOString().slice(0, 10) === deadline;
  if (!customer || customer.length > 120) questions.add("Enter or check the customer name.");
  if (!validDate) questions.add("Enter or check the delivery date.");
  if (!proposal.items.length) questions.add("Add the products requested by the customer.");
  const items = proposal.items.map((item, index) => {
    const label = "Item " + (index + 1);
    const variant = catalog.find(entry => entry.id === item.variantId);
    const version = variant?.versions.find(entry => entry.id === item.versionId);
    const quantity = item.quantity;
    const validQuantity = quantity !== undefined && Number.isSafeInteger(quantity) && quantity > 0 && quantity <= 100000;
    const validPrice = typeof item.offeredUnitPrice === "string" && /^[0-9]{1,7}(\.[0-9]{1,2})?$/.test(item.offeredUnitPrice);
    if (!variant) questions.add(label + ": select the matching product, size and colour.");
    if (variant && !version) questions.add(label + ": select a saved production method.");
    if (!validQuantity) questions.add(label + ": check the quantity.");
    if (!validPrice) questions.add(label + ": check the offered unit price.");
    return { description: item.description, variantId: variant?.id, versionId: version?.id,
      quantity: validQuantity ? quantity : undefined, offeredUnitPrice: validPrice ? item.offeredUnitPrice : undefined };
  });
  return { customer: customer && customer.length <= 120 ? customer : undefined, deadline: validDate ? deadline : undefined,
    items, instructions: proposal.instructions, questions: [...questions] };
}

export default function OrderIntake({ catalog, singleItem, onApply, onManual }: {
  catalog: Variant[]; singleItem: boolean; onApply: (proposal: IntakeProposal) => string | undefined; onManual: () => void;
}) {
  const { language, t } = useLanguage();
  const adapter = getOrderIntakeAdapter();
  const [mode, setMode] = useState<typeof entries[number]["mode"]>("manual");
  const [email, setEmail] = useState("");
  const [transcript, setTranscript] = useState("");
  const [proposal, setProposal] = useState<IntakeProposal>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const action = useRef<AbortController | null>(null);
  const dictation = useDictation(language + "-IN", text => {
    setTranscript(previous => [previous, text].filter(Boolean).join(" ").slice(0, maxSourceLength));
    setProposal(undefined);
  });
  useEffect(() => () => { action.current?.abort(); }, []);
  const [busy, setBusy] = useState(false);
  const input = mode === "email" ? email : transcript;
  const tooMany = singleItem && (proposal?.items.length ?? 0) > 1;

  async function extract() {
    if (mode === "manual" || !adapter.connected || !input.trim() || busy || dictation.listening) return;
    const controller = new AbortController();
    action.current = controller;
    setBusy(true);
    setProposal(undefined);
    setError("");
    try {
      const response = await adapter.extract({ channel: mode, text: input.trim() }, controller.signal);
      if (!controller.signal.aborted) setProposal(validateProposal(response, catalog));
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Could not extract the order. You can enter it manually.");
    } finally {
      if (action.current === controller) {
        action.current = null;
        setBusy(false);
      }
    }
  }

  return <Card className="order-intake">
    <h2>How would you like to enter the order?</h2>
    <div className="intake-options" role="group" aria-label="Order entry method">
      {entries.map(({ mode: option, label, Icon }) => <Button key={option} className="button--outline" aria-pressed={mode === option}
        onClick={() => {
          if (mode === option) return;
          if (dictation.listening) dictation.toggle();
          action.current?.abort(); action.current = null;
          setBusy(false); setMode(option); setProposal(undefined); setError(""); setNotice("");
        }}><Icon size={19} aria-hidden="true" />{t(label)}</Button>)}
    </div>
    {mode !== "manual" && <div className="intake-content">
      {!adapter.connected && <p role="status"><strong>Automatic extraction is not connected yet.</strong> Use the form below to enter the order.</p>}
      {mode === "voice" && <>
        <div className="actions">
          <Button className="button--outline" disabled={!dictation.supported || busy} onClick={dictation.toggle}>
            <Mic size={17} aria-hidden="true" />{dictation.listening ? "Stop microphone" : "Start microphone"}
          </Button>
          <p className="muted">Your browser may process audio online. Avoid sensitive customer details.</p>
        </div>
        {(!dictation.supported || dictation.failed) && <p role="status">Voice input is unavailable. Type the description or use the manual form.</p>}
      </>}
      <div className="field">
        <label htmlFor="intake-source">{mode === "email" ? "Order email" : "Order description or transcript"}</label>
        <textarea id="intake-source" rows={4} maxLength={maxSourceLength} value={input} disabled={busy}
          placeholder={mode === "email" ? "Paste the order email here" : "Speak or type the details here"}
          onChange={event => {
            if (mode === "email") setEmail(event.target.value);
            else setTranscript(event.target.value);
            setProposal(undefined); setError(""); setNotice("");
          }} />
      </div>
      <div className="actions">
        <Button disabled={!adapter.connected || !input.trim() || busy || dictation.listening} onClick={extract}>
          {busy ? "Extracting…" : "Extract order details"}
        </Button>
        <Button className="button--outline" onClick={onManual}>Go to order form</Button>
      </div>
      {error && <State kind="error">{error}</State>}
      {notice && <p role="status">{notice}</p>}
      {proposal && <div className="intake-review">
        <h3>Review extracted details</h3>
        <p>Check these details against the customer's request before saving the draft.</p>
        <dl className="quote-values">
          <div><dt>Customer</dt><dd>{proposal.customer ?? "Needs review"}</dd></div>
          <div><dt>Delivery date</dt><dd>{proposal.deadline ?? "Needs review"}</dd></div>
        </dl>
        <ul className="split-list">{proposal.items.map((item, index) => <li key={index}>
          <strong>{item.description || "Item " + (index + 1)}</strong>
          <p>{catalog.find(entry => entry.id === item.variantId)?.label ?? "Product needs review"} · {item.quantity ?? "Quantity needs review"} · {item.offeredUnitPrice !== undefined ? "₹" + item.offeredUnitPrice : "Price needs review"}</p>
        </li>)}</ul>
        {proposal.instructions && <p className="intake-instructions"><strong>Special instructions for review</strong><br />{proposal.instructions}<br /><span className="muted">Instructions are not stored in the current order draft.</span></p>}
        {proposal.questions.length > 0 && <ul className="intake-questions">{proposal.questions.map(question => <li key={question}>{question}</li>)}</ul>}
        {tooMany && <p>This workspace accepts one item per draft. Enter the products as separate drafts.</p>}
        <Button disabled={tooMany || Boolean(notice)} onClick={() => {
          const problem = onApply(proposal);
          if (problem) { setError(problem); return; }
          setError(""); setNotice("Details added to the form. Review them before saving.");
        }}>Add details to form</Button>
      </div>}
    </div>}
  </Card>;
}
