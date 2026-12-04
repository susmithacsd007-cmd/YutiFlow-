import { ArrowRight, AudioLines, Mail, Mic, Send, Sparkles, SquarePen } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { displayOrderReference, findOrderReferences, validOrderContext } from "../api/orderContext";
import { isLive, request, retryKey } from "../api/client";
import { disruptionAdapter } from "../api/disruptions";
import { ordersApi } from "../api/orders";
import { useQuery } from "../api/useQuery";
import { Button, Chip, State } from "../components/ui";
import RecoveryPanel from "../components/RecoveryPanel";
import RecoveryCanvas from "../components/RecoveryCanvas";
import { useDictation } from "../components/useDictation";
import type { DisruptionDraft, Extraction, RecoveryComparison, RecoveryOption } from "../types/disruptions";

const loadResources = async () => isLive ? Promise.all([
  request<{id: number; name: string}[]>("/members"), ordersApi.dashboard(),
]) : null;

const blank: DisruptionDraft = { orderId: "", type: "other", details: "" };
const types = [
  ["material_delay", "Material delay", "सामग्री में देरी"],
  ["member_unavailable", "Member unavailable", "सदस्य अनुपलब्ध"],
  ["other", "Other", "अन्य"],
] as const;
const modes = ["text", "voice"] as const;

export default function YuktiAI() {
  const { data: orders } = useQuery(ordersApi.list);
  const { data: resources } = useQuery(loadResources);
  const eligible = orders?.filter((order) => ["confirmed", "in_production", "ready"].includes(order.status)) ?? [];
  const [params, setParams] = useSearchParams();
  const [draft, setDraft] = useState<DisruptionDraft>({ ...blank, orderId: validOrderContext(params.get("order")) });
  const [mode, setMode] = useState<typeof modes[number] | "email">("text");
  const [language, setLanguage] = useState<"en" | "hi">(() => localStorage.getItem("yukti.workspace.language") === "hi" ? "hi" : "en");
  const hi = language === "hi";
  const tr = (english: string, hindi: string) => hi ? hindi : english;
  const [text, setText] = useState("");
  const [recorded, setRecorded] = useState<{ id: string; options: RecoveryOption[] }>();
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [source, setSource] = useState<"local" | "backend">();
  const [comparison, setComparison] = useState<RecoveryComparison>();
  const [investigation, setInvestigation] = useState<Extraction["investigation"]>();
  const [approved, setApproved] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [error, setError] = useState("");
  const [intakeNote, setIntakeNote] = useState("");
  const [issueSelected, setIssueSelected] = useState(false);
  const [trace, setTrace] = useState<string[]>([]);
  const [questions, setQuestions] = useState<string[]>([]);
  const requestKey = useRef(retryKey());
  const results = useRef<HTMLDivElement>(null);
  const voice = useDictation(hi ? "hi-IN" : "en-IN", (transcript) => setText((old) => [old, transcript].filter(Boolean).join(" ").slice(0, 1000)));
  const modeCopy = {
    text: { label: tr("Text", "टेक्स्ट"), icon: SquarePen },
    voice: { label: tr("Voice", "आवाज़"), icon: Mic },
    email: { label: tr("Paste email", "ईमेल पेस्ट करें"), icon: Mail },
  };

  function extractLocally() {
    const details = text.trim();
    if (!details) return;
    const refs = new Set(findOrderReferences(details));
    const matches = eligible.filter((order) => refs.has(order.id.toUpperCase()));
    const member = /absent|unavailable|can.?t work|cannot work|अनुपलब्ध|नहीं आ|नहीं आए|काम नहीं/iu.test(details);
    const delay = /delay|late|arriv|supplier|delivery|देरी|देर|आपूर्ति|पहुँच|पहुंच/iu.test(details);
    setDraft({ orderId: matches.length === 1 ? matches[0].id : draft.orderId,
      type: member && !delay ? "member_unavailable" : delay && !member ? "material_delay" : "other", details });
    setIssueSelected(member !== delay);
    setIntakeNote(tr("Checked with built-in rules. Review the order and issue before saving.", "स्थानीय नियमों से जाँचा। सहेजने से पहले ऑर्डर और समस्या जाँचें।"));
    setQuestions(member && delay ? [tr("Both a supply and a member update were found. Choose the primary issue.", "सामग्री और सदस्य दोनों का अपडेट मिला। मुख्य समस्या चुनें।")] : !member && !delay ? [tr("What changed? Choose the issue type below.", "क्या बदला? नीचे समस्या का प्रकार चुनें।")] : []);
    setTrace([]);
    setInvestigation(undefined);
    setSource("local");
    setReviewOpen(true);
    setError("");
  }

  async function submitProblem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!text.trim() || busy || recorded) return;
    if (!isLive) { extractLocally(); return; }
    setBusy(true);
    setChecking(true);
    setError("");
    try {
      const result = await disruptionAdapter.extract(text.trim());
      const references = new Set(findOrderReferences(text));
      const matchingOrders = eligible.filter((order) => references.has(order.id.toUpperCase()));
      const orderId = eligible.some((order) => order.id === result.draft.orderId)
        ? result.draft.orderId : matchingOrders.length === 1 ? matchingOrders[0].id : "";
      setDraft({ ...result.draft, orderId, details: text.trim() });
      setInvestigation(result.draft.orderId === orderId ? result.investigation : undefined);
      setIssueSelected(result.draft.type !== "other");
      setTrace(result.traces.map(displayOrderReference));
      setQuestions(result.questions ?? []);
      setIntakeNote(tr("Review the extracted details before saving.", "सहेजने से पहले निकाली गई जानकारी जाँचें।"));
      setSource("backend");
      setReviewOpen(true);
    } catch (failure) {
      extractLocally();
      setError(failure instanceof Error ? failure.message : tr("AI preview is unavailable. Review the built-in check.", "AI उपलब्ध नहीं है। स्थानीय जाँच देखें।"));
    } finally {
      setBusy(false);
      setChecking(false);
    }
  }

  async function record(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || recorded || !issueSelected || !draft.orderId || !draft.details || text.trim() !== draft.details) return;
    setBusy(true);
    setError("");
    try {
      const checked = { ...draft, details: text.trim() };
      setRecorded(await disruptionAdapter.record(checked, requestKey.current(checked)));
      setReviewOpen(false);
      results.current?.scrollIntoView({ block: "nearest" });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : tr("Could not save disruption.", "समस्या सहेजी नहीं जा सकी।"));
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    requestKey.current = retryKey();
    setDraft({ ...blank, orderId: validOrderContext(params.get("order")) });
    setIssueSelected(false);
    setText("");
    setRecorded(undefined);
    setComparison(undefined);
    setInvestigation(undefined);
    setApproved(false);
    setSource(undefined);
    setReviewOpen(false);
    setIntakeNote("");
    setTrace([]);
    setQuestions([]);
    setError("");
  }


  const selectedOrder = eligible.find(order => order.id === draft.orderId);

  return <div className="recovery-workspace recovery-workflow" lang={language}>
    <header className="recovery-hero">
      <div><span className="recovery-kicker"><Sparkles size={17} aria-hidden="true" /> Yukti AI</span>
        <h1>{tr("Recovery workspace", "रिकवरी कार्यक्षेत्र")}</h1>
      </div>
      <Chip tone="neutral">{tr("Synthetic data", "परीक्षण डेटा")}</Chip>
    </header>
    <div ref={results} className="workflow-results">
      <RecoveryCanvas report={source ? draft : undefined} order={selectedOrder} source={source} saved={Boolean(recorded)}
        comparison={comparison} investigation={investigation} approved={approved} traces={trace} busy={checking} sample={!isLive} tr={tr} />
      {recorded && <section className="workflow-plan" aria-label={tr("Review recovery options", "रिकवरी विकल्प देखें")}>
        {isLive
          ? <RecoveryPanel key={recorded.id} orderId={draft.orderId} disruptionId={recorded.id} language={language}
              onResult={setComparison} onApproval={setApproved} />
          : <div className="recovery-results-inner">
              <h2>{tr("Sample recovery options", "नमूना रिकवरी विकल्प")}</h2>
              <p>{tr("These examples are for reference. No resource checks or approvals ran.", "ये केवल उदाहरण हैं। संसाधन जाँच या मंज़ूरी नहीं हुई।")}</p>
              <div className="recovery-options">{recorded.options.map(option =>
                <article key={option.label}><h3>{option.label}</h3><p>{option.impact}</p><p>{option.assumption}</p></article>)}</div>
            </div>}
      </section>}
    </div>
    <section className="workflow-composer" aria-label={tr("Report a problem", "समस्या बताएँ")}>
      {reviewOpen && <div className="workflow-review">
        <div className="spread"><h2>{tr("Review report", "रिपोर्ट जाँचें")}</h2>
          <Button className="button--outline" onClick={() => setReviewOpen(false)}>{tr("Collapse", "बंद करें")}</Button>
        </div>
        {intakeNote && <p className="muted" role="status">{intakeNote}</p>}
        {questions.map(question => <p className="recovery-note" key={question}>{question}</p>)}
        <form onSubmit={record}>
          <fieldset disabled={busy || Boolean(recorded)} className="workflow-review-fields">
            <div className="field"><label htmlFor="recovery-order">{tr("Affected order", "प्रभावित ऑर्डर")}</label>
              <select id="recovery-order" required value={selectedOrder?.id ?? ""} onChange={event => {
                const orderId = event.target.value;
                setInvestigation(undefined); setTrace([]);
                setDraft({ ...draft, orderId, affectedMemberId: undefined, affectedMaterialId: undefined });
                setParams(orderId ? {order: orderId} : {});
              }}>
                <option value="">{tr("Select an order", "ऑर्डर चुनें")}</option>
                {eligible.map(order => <option key={order.id} value={order.id}>{displayOrderReference(order.id)} · {order.customer}</option>)}
              </select>
            </div>
            <div className="field"><label htmlFor="recovery-type">{tr("Issue type", "समस्या का प्रकार")}</label>
              <select id="recovery-type" required value={issueSelected ? draft.type : ""} onChange={event => {
                setIssueSelected(Boolean(event.target.value));
                setDraft({ ...draft, type: (event.target.value || "other") as DisruptionDraft["type"], affectedMemberId: undefined, affectedMaterialId: undefined });
              }}>
                <option value="">{tr("Choose an issue", "समस्या चुनें")}</option>
                {types.map(([key, en, hindi]) => <option key={key} value={key}>{tr(en, hindi)}</option>)}
              </select>
            </div>
            {resources && draft.type === "member_unavailable" && <div className="field"><label htmlFor="recovery-member">{tr("Affected member", "प्रभावित सदस्य")}</label>
              <select id="recovery-member" value={draft.affectedMemberId ?? ""} onChange={event => setDraft({ ...draft, affectedMemberId: Number(event.target.value) || undefined })}>
                <option value="">{tr("Unknown", "अज्ञात")}</option>{resources[0].map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>}
            {resources && draft.type === "material_delay" && <div className="field"><label htmlFor="recovery-material">{tr("Affected material", "प्रभावित सामग्री")}</label>
              <select id="recovery-material" value={draft.affectedMaterialId ?? ""} onChange={event => setDraft({ ...draft, affectedMaterialId: Number(event.target.value) || undefined })}>
                <option value="">{tr("Unknown", "अज्ञात")}</option>{resources[1].materials.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>}
            <Button type="submit" disabled={!selectedOrder || !draft.details || !issueSelected || text.trim() !== draft.details}>
              {tr("Confirm and save", "पुष्टि करें और सहेजें")}<ArrowRight size={16} aria-hidden="true" />
            </Button>
          </fieldset>
        </form>
      </div>}
      {error && <State kind="error">{error}</State>}
      {recorded ? <div className="spread"><span>{tr("Report saved", "रिपोर्ट सहेजी गई")} · {displayOrderReference(draft.orderId)}</span>
        <Button className="button--outline" onClick={reset}>{tr("New case", "नई समस्या")}</Button>
      </div> : <>
        <form className="workflow-send" onSubmit={submitProblem}>
          <div className="field">
            <label className="sr-only" htmlFor="recovery-update">{mode === "email" ? tr("Email subject and message", "ईमेल का विषय और संदेश") : tr("Disruption details", "समस्या का विवरण")}</label>
            <textarea id="recovery-update" value={text} maxLength={1000} rows={2} required disabled={busy}
              placeholder={mode === "email" ? tr("Paste the email subject and message…", "ईमेल विषय और संदेश पेस्ट करें…")
                : tr("Tell Yukti AI what happened…", "युक्ति AI को बताएँ क्या हुआ…")}
              onChange={event => setText(event.target.value)} />
          </div>
          <Button type="submit" disabled={busy || voice.listening || !text.trim()}>
            <Send size={18} aria-hidden="true" />{checking ? tr("Checking…", "जाँच जारी…") : tr("Check problem", "समस्या जाँचें")}
          </Button>
        </form>
        <div className="workflow-tools">
          {([...modes, "email"] as const).map(key => {
            const { label, icon: Icon } = modeCopy[key];
            return <Button key={key} className="button--outline" aria-pressed={mode === key} disabled={busy || voice.listening} onClick={() => {
              setMode(key); if (key === "email") document.getElementById("recovery-update")?.focus();
            }}><Icon size={16} aria-hidden="true" />{label}</Button>;
          })}
          <Button className="button--outline" aria-expanded={reviewOpen} onClick={() => setReviewOpen(value => !value)}>
            {selectedOrder ? displayOrderReference(selectedOrder.id) + " · " : ""}{tr("Order and issue", "ऑर्डर और समस्या")}
          </Button>
          <select aria-label={tr("Language", "भाषा")} value={language} disabled={busy || voice.listening}
            onChange={event => { const choice = event.target.value === "hi" ? "hi" : "en"; setLanguage(choice); localStorage.setItem("yukti.workspace.language", choice); }}>
            <option value="en">English</option><option value="hi">हिन्दी</option>
          </select>
        </div>
        {mode === "voice" && <div className="workflow-voice">
          <Button className="button--outline" disabled={!voice.supported || busy} onClick={voice.toggle}>
            <AudioLines size={17} aria-hidden="true" />{voice.listening ? tr("Stop listening", "सुनना बंद करें") : tr("Start microphone", "माइक्रोफ़ोन चालू करें")}
          </Button>
          <p className="muted">{!voice.supported || voice.failed ? tr("Voice is unavailable. You can type instead.", "आवाज़ उपलब्ध नहीं है। नीचे लिखें।")
            : tr("Use synthetic details. Your browser may process audio online.", "केवल परीक्षण जानकारी बोलें। ब्राउज़र आवाज़ ऑनलाइन संसाधित कर सकता है।")}</p>
        </div>}
      </>}
    </section>
  </div>;
}
