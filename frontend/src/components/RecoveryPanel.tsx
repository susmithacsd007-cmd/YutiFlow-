import { dateTimeLabel as dateLabel, shgDateTimeToIso } from "../api/dates";
import { StatusIndicator } from "./StatusIndicator";
import { useLanguage, type Language } from "./Language";
import { displayOrderReference } from "../api/orderContext";
import { ArrowRight, CalendarClock, Volume2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, retryKey } from "../api/client";
import { recoveryApi } from "../api/disruptions";
import { Button, Field, State } from "../components/ui";
import type { RecoveryComparison } from "../types/disruptions";

const titles: Record<string, string> = {
  extend_deadline: "Extend deadline",
  reassign_or_reschedule: "Reassign or reschedule",
  adjust_quantity: "Adjust quantity",
};

export default function RecoveryPanel({ orderId, disruptionId, language, onResult, onApproval }: {
  orderId: string; disruptionId: string; language: Language;
  onResult: (result?: RecoveryComparison) => void; onApproval: (approved: boolean) => void;
}) {
  const { t } = useLanguage();
  const hi = language === "hi";
  const tr = (english: string, hindi: string) => hi ? hindi : t(english);
  const [audioError, setAudioError] = useState("");
  useEffect(() => () => { window.speechSynthesis?.cancel(); }, [language]);
  const simulateKey = useRef(retryKey());
  const approvalKey = useRef(retryKey());
  const [due, setDue] = useState("");
  const [result, setResult] = useState<RecoveryComparison>();
  const [agreement, setAgreement] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dismissed, setDismissed] = useState(false);
  const dateInput = useRef<HTMLInputElement>(null);
  useEffect(() => { onResult(result); }, [onResult, result]);
  useEffect(() => { onApproval(approved); }, [onApproval, approved]);

  async function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDismissed(false);
    try {
      const date = shgDateTimeToIso(due);
      setResult(await recoveryApi.simulate(orderId, Number(disruptionId), date, simulateKey.current(date)));
      setAgreement("");
      setConfirmed(false);
      simulateKey.current = retryKey();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not compare recovery options.");
    } finally {
      setBusy(false);
    }
  }

  async function approve(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!result || !confirmed || !agreement.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const input = { candidateId: result.candidateId, revision: result.order.revision, confirmed, customerAgreement: agreement };
      await recoveryApi.approve(result.planId, input, approvalKey.current([result.planId, input]));
      setApproved(true);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setResult(undefined);
        simulateKey.current = retryKey();
      }
      setError(failure instanceof Error ? failure.message : "Could not approve the deadline change.");
    } finally {
      setBusy(false);
    }
  }

  function readPlan() {
    if (!result || !window.speechSynthesis) return;
    setAudioError("");
    const message = hi
      ? `ऑर्डर ${displayOrderReference(orderId)}। ${result.order.accepted} स्वीकार हुए और ${result.remainingQuantity} बाकी हैं। प्रस्तावित समय सीमा ${dateLabel(result.proposedDueAt)}। ग्राहक की सहमति लें और काम तथा सामग्री की उपलब्धता अलग से जाँचें।`
      : `Order ${displayOrderReference(orderId)}. ${result.order.accepted} accepted and ${result.remainingQuantity} remaining. Proposed deadline ${dateLabel(result.proposedDueAt)}. Confirm customer agreement and verify labour and materials separately.`;
    const speech = new SpeechSynthesisUtterance(message);
    speech.lang = hi ? "hi-IN" : "en-IN";
    const voices = window.speechSynthesis.getVoices();
    const voice = voices.find((item) => item.lang.toLowerCase().startsWith(speech.lang.split("-")[0]));
    if (voices.length && !voice) {
      setAudioError(tr("No matching browser voice. Read the summary below.", "इस भाषा की आवाज़ उपलब्ध नहीं है। नीचे सारांश पढ़ें।"));
      return;
    }
    if (voice) speech.voice = voice;
    speech.onerror = (event) => {
      if (!["interrupted", "canceled"].includes(event.error)) setAudioError(tr("Audio unavailable. The full summary is below.", "ऑडियो उपलब्ध नहीं है। पूरा सारांश नीचे है।"));
    };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
  }

  return <div className="recovery-results-inner">
    {!approved && <form className="recovery-date-form" onSubmit={simulate}>
      <Field ref={dateInput} label={tr("Proposed deadline (IST)", "प्रस्तावित समय सीमा (स्थानीय समय)")} type="datetime-local" required value={due}
        onChange={(event) => { setDue(event.target.value); setResult(undefined); setAudioError(""); }} />
      <Button type="submit" disabled={busy}>{busy ? tr("Working…", "काम हो रहा है…") : tr("Compare recovery options", "रिकवरी विकल्पों की तुलना करें")}<ArrowRight size={16}/></Button>
    </form>}
    {error && <State kind="error">{error}</State>}
    {dismissed && <p role="status">{tr("Proposal dismissed. The order is unchanged.", "प्रस्ताव हटाया गया। ऑर्डर में बदलाव नहीं हुआ।")}</p>}
    {result ? <>
      <div className="recovery-stats">
        <div><span>{tr("Accepted", "स्वीकृत")}</span><strong>{result.order.accepted}</strong></div>
        <div><span>{tr("Remaining", "बाकी")}</span><strong>{result.remainingQuantity}</strong></div>
        <div><span>{tr("Unassigned hours", "बिना आवंटन के घंटे")}</span><strong>{result.resources.confirmedUnassignedHours}</strong></div>
      </div>
      <article className="recovery-recommendation">
        <div className="spread"><span className="recovery-section-title"><CalendarClock size={19}/>{tr("Action you can review", "समीक्षा योग्य कदम")}</span>
          <StatusIndicator tone="warning">{tr("Customer agreement needed", "ग्राहक की सहमति चाहिए")}</StatusIndicator></div>
        <h3>{tr("Extend the deadline", "समय सीमा बढ़ाएँ")}</h3>
        <p>{dateLabel(result.order.dueAt)} → <strong>{dateLabel(result.proposedDueAt)}</strong></p>
        <p>{tr("Delivery quantity, completion date and extra cost are unverified.", "डिलीवरी की मात्रा, पूरा होने की तारीख और अतिरिक्त खर्च सत्यापित नहीं हैं।")}</p>
        <p>{tr("Confirm the new date with the customer. Check materials and labour before promising completion.", "नई तारीख ग्राहक से तय करें। काम पूरा करने का वादा करने से पहले सामग्री और श्रम की उपलब्धता जाँचें।")}</p>
        <Button className="button--outline" disabled={!window.speechSynthesis} onClick={readPlan}><Volume2 size={16}/>{tr("Read plan aloud", "प्लान सुनें")}</Button>
        {audioError && <p role="status">{audioError}</p>}
      </article>
      <details><summary>{tr("Resource details and other options", "संसाधनों का विवरण और अन्य विकल्प")}</summary>
      <div className="recovery-options ai-form">
        <article><h3>{tr("Resource check", "संसाधनों की जाँच")}</h3>
          <p><strong>{tr("Affected orders", "प्रभावित ऑर्डर")}</strong> {result.affectedOrders.map(displayOrderReference).join(", ")}</p>
          {result.resources.materials.map((material) => <p key={material.materialId}>#{material.materialId} · {material.verifiedFree} {material.unit} {tr("verified free", "सत्यापित उपलब्ध")} · {material.incoming} {material.unit} {tr("expected", "आने की उम्मीद")}</p>)}
          {result.limitingResources.map((item) => <p key={item}>{item}</p>)}
        </article>
        <article><h3>{tr("Other options", "अन्य विकल्प")}</h3>
          {result.options.filter((option) => option.action !== "extend_deadline").map((option) => <p key={option.action}><strong>
            {hi ? (option.action === "adjust_quantity" ? "मात्रा बदलें" : "काम दोबारा आवंटित करें") : titles[option.action]}
          </strong> · {tr("Needs verification", "सत्यापन आवश्यक")}</p>)}
          <p>{tr("On-time quantity, completion date, cost and earnings remain unknown until the proposed work is verified.", "समय पर मात्रा, पूर्णता की तारीख, लागत और कमाई सत्यापन तक अज्ञात हैं।")}</p>
        </article>
      </div>
      </details>
      {approved ? <p className="confirmation-notice ai-form" role="status">{tr("Deadline change approved and saved.", "समय सीमा का बदलाव मंज़ूर हुआ और सहेजा गया।")}</p> :
        <form className="order-form ai-form" onSubmit={approve}>
          <Field label={tr("Customer agreement reference", "ग्राहक की सहमति का विवरण")} required maxLength={500} value={agreement} onChange={(event) => setAgreement(event.target.value)} />
          <label className="check-field"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
            {tr("I verified the customer’s agreement to this deadline change.", "मैंने समय सीमा बदलने के लिए ग्राहक की सहमति जाँची है।")}</label>
          <div className="actions">
            <Button type="submit" disabled={busy || !confirmed || !agreement.trim()}>{tr("Approve deadline change", "समय सीमा का बदलाव मंज़ूर करें")}</Button>
            <Button className="button--outline" disabled={busy} onClick={() => dateInput.current?.focus()}>{tr("Modify date", "तारीख बदलें")}</Button>
            <Button className="button--outline" disabled={busy} onClick={() => {
              setResult(undefined); setAgreement(""); setConfirmed(false); setDismissed(true); dateInput.current?.focus();
            }}>{tr("Dismiss proposal", "प्रस्ताव हटाएँ")}</Button>
          </div>
        </form>}
    </> : <div className="recovery-wait recovery-wait--compact"><span className="recovery-wait-icon"><CalendarClock size={30}/></span>
      <h3>{tr("Compare a proposed date", "प्रस्तावित तारीख की तुलना करें")}</h3>
      <p>{tr("Choose a later deadline to check the order’s current progress and available resources.", "मौजूदा प्रगति और उपलब्ध संसाधन देखने के लिए आगे की समय सीमा चुनें।")}</p></div>}
  </div>;
}
