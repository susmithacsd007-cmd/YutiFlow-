import { useEffect, useState } from "react";
import { Mic } from "lucide-react";
import { assistant, issues, recoveryApi, type Alternative, type Issue, type RecoveryReview, type RecoveryStatus, type Simulation } from "../api/assistant";
import { request } from "../api/client";
import { setupApi, type SetupData } from "../api/setup";
import { dateTime, money, type Workspace } from "../api/workflow";
import AssistantExplanation from "./AssistantExplanation";
import { useLanguage } from "./Language";
import { Button, Field, State } from "./ui";
import { useDictation } from "./useDictation";
import WorkflowForm from "./WorkflowForm";

export default function OrderRecovery({workspace, reload}: {workspace: Workspace; reload: () => void}) {
  const {t, language} = useLanguage();
  const {order, progress} = workspace;
  const [status, setStatus] = useState<RecoveryStatus>();
  const [loadError, setLoadError] = useState("");
  const [revision, setRevision] = useState(0);
  const [allocation, setAllocation] = useState("");
  const [preview, setPreview] = useState<RecoveryReview>();
  const [simulation, setSimulation] = useState<Simulation>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [applied, setApplied] = useState(false);
  const refresh = () => setRevision(value => value + 1);
  const withdrawals = progress.risks.filter(risk => risk.cause === "member_unavailable" && risk.evidence.allocation_id);
  const choices = new Map(workspace.offers.filter(offer => offer.allocation_id).map(offer => [offer.allocation_id, offer.member_name]));
  const selected = Number(allocation || withdrawals[0]?.evidence.allocation_id) || 0;

  useEffect(() => {
    let active = true;
    setLoadError("");
    recoveryApi.order(order.id).then(value => { if (active) setStatus(value); })
      .catch((failure: Error) => { if (active) setLoadError(failure.message); });
    return () => { active = false; };
  }, [order.id, revision]);

  async function compare(prepare: boolean) {
    if (!selected || busy) return;
    setError(""); setBusy(true); setSimulation(undefined);
    try {
      if (prepare) setSimulation(await recoveryApi.simulate(order.id, selected));
      else { setPreview(undefined); setPreview(await assistant.recovery(order.id, selected, language)); }
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  return <div className="assistant-flow" id="recovery">
    <DisruptionReport order={order} saved={reload}/>
    {loadError && <State kind="error">{loadError}</State>}
    {status?.reports.length ? <details><summary>{t("Confirmed disruption reports")}</summary><ul>
      {status.reports.map(report => <li key={report.id}>
        <strong>{t(issues[report.type as Issue] ?? report.type.replaceAll("_", " "))}</strong>
        {[report.member, report.material, dateTime(report.confirmed_at, language)].filter(Boolean).map(value => ` · ${value}`).join("")}
        <p>{report.raw_message}</p>
      </li>)}
    </ul></details> : null}
    <section className="assistant-flow">
      <h3>{t("Compare recovery options")}</h3>
      {progress.risks.length > 0 && <ul>{progress.risks.map(risk => <li key={risk.id}>{t(risk.reason)}</li>)}</ul>}
      {order.status !== "confirmed" || !withdrawals.length ? <p>{t("Recovery simulation is available for verified member withdrawal with unfinished piece work on a confirmed order.")}</p> : <>
        <label className="field">{t("Withdrawn assignment")}<select value={selected} disabled={busy} onChange={event => {
          setAllocation(event.target.value); setPreview(undefined); setSimulation(undefined); setError("");
        }}>{withdrawals.map(risk => <option key={risk.id} value={risk.evidence.allocation_id}>
          {choices.get(risk.evidence.allocation_id ?? null) ?? t("Work allocation {id}", {id: Number(risk.evidence.allocation_id)})} · {t("Unreported units")} {risk.evidence.remaining}
        </option>)}</select></label>
        <div className="actions"><Button disabled={busy} onClick={() => void compare(false)}>{busy ? "Checking…" : "Compare with Yukti AI"}</Button></div>
      </>}
      {error && <State kind="error">{error}</State>}
      {preview && <>
        <RecoveryOptions options={preview.evidence.alternatives.map(option => ({...option, label: t("Option {number}", {number: option.option}), key: option.option,
          recommended: option.option === preview.evidence.recommended_option}))}/>
        {preview.evidence.recommended_option === null && <p>{t(preview.evidence.reason ?? "No verified option can finish all remaining work on time.")}</p>}
        <AssistantExplanation answer={preview}/>
        {preview.evidence.recommended_option !== null && !simulation && <div className="actions">
          <Button className="button--outline" disabled={busy} onClick={() => void compare(true)}>{busy ? "Checking…" : "Prepare current options for member review"}</Button>
        </div>}
      </>}
      {simulation && <section><h4>{t("Choose an option to share")}</h4>
        {!simulation.alternatives.some(option => option.feasibility === "feasible") && <p>{t(simulation.reason ?? "No verified option can finish all remaining work on time.")}</p>}
        <RecoveryOptions options={simulation.alternatives.map(option => ({...option, key: option.id, label: option.member_name ?? t("Replacement member")} ))} />
        {simulation.alternatives.some(option => option.feasibility === "feasible") && <WorkflowForm label="Send consent request" run={data => recoveryApi.share(Number(data.get("candidate")))}
          saved={() => {setSimulation(undefined); setPreview(undefined); refresh();}}>
          <label className="field">{t("Replacement and completion time")}<select name="candidate" required defaultValue="">
            <option value="" disabled>{t("Select a recovery option")}</option>
            {simulation.alternatives.filter(option => option.feasibility === "feasible").map(option => <option key={option.id} value={option.id}>{option.member_name} · {dateTime(option.completion, language)}</option>)}
          </select></label>
          <p>{t("Both affected members will see the request in My Work. Sending a new request replaces any pending request for this order.")}</p>
        </WorkflowForm>}
      </section>}
    </section>
    <section><div className="spread"><h3>{t("Member consent and coordinator approval")}</h3>
      {status?.reviews.some(option => option.status === "open") && <Button className="button--outline" onClick={refresh}>{t("Check consent status")}</Button>}
    </div>
      {applied && <p role="status">{t("Recovery applied. The work assignment has been updated.")}</p>}
      {!status && !loadError && <State kind="loading">Checking recovery requests…</State>}
      {status && !status.reviews.length && <p>{t("No recovery options have been shared for this order.")}</p>}
      {status?.reviews.map(option => <article key={option.id} className="workflow-record">
        <h4>{option.replacement} · {t(option.status === "approved" ? "Applied" : option.status === "stale" ? "Needs a new simulation" : option.status === "rejected" ? "Replaced" : "Awaiting approval")}</h4>
        <p>{t("Quantity")} {option.quantity} · {t("Agreed piece rate")} {money(option.rate, language)} · {t("Planned completion")} {dateTime(option.completion, language)}</p>
        <ul><li>{option.source_member} · {t(option.source_consented ? "Consented" : "Awaiting consent")}</li>
          <li>{option.replacement} · {t(option.replacement_consented ? "Consented" : "Awaiting consent")}</li></ul>
        {option.status === "open" && <WorkflowForm label="Approve and apply recovery" disabled={!option.source_consented || !option.replacement_consented}
          run={(data, key) => recoveryApi.apply(option.id, data.get("reference"), key)} saved={() => {setApplied(true); reload();}}>
          <Field name="reference" label="Coordinator approval reference" required maxLength={500}/>
          <label><input type="checkbox" required/> {t("I approve moving the remaining work on these terms.")}</label>
        </WorkflowForm>}
      </article>)}
    </section>
  </div>;
}

function RecoveryOptions({options}: {options: (Alternative & {key: number; label: string; recommended?: boolean})[]}) {
  const {t, language} = useLanguage();
  if (!options.length) return null;
  return <div className="inventory-table-scroll"><table className="inventory-table assistant-table">
    <caption>{t("Verified recovery alternatives")}</caption>
    <thead><tr>{["Option", "Feasibility", "Quantity", "Planned completion", "Extra cost", "Deadline impact"].map(label => <th key={label} scope="col">{t(label)}</th>)}</tr></thead>
    <tbody>{options.map(option => <tr key={option.key}>
      <th scope="row">{option.label}{option.recommended && <small>{t("Recommended")}</small>}</th>
      <td>{t(option.feasibility)}{option.reason && <small>{t(option.reason)}</small>}</td>
      <td>{option.quantity}</td><td>{dateTime(option.completion, language)}</td><td>{money(option.additional_cost, language)}</td>
      <td>{Number(option.deadline_impact_seconds) > 0 ? t("{minutes} minutes late", {minutes: Math.ceil(Number(option.deadline_impact_seconds) / 60)}) : t("No delay")}</td>
    </tr>)}</tbody>
  </table></div>;
}

function DisruptionReport({order, saved}: {order: Workspace["order"]; saved: () => void}) {
  const {t, language} = useLanguage();
  const [description, setDescription] = useState("");
  const [issue, setIssue] = useState<Issue | "">("");
  const [analysis, setAnalysis] = useState<Awaited<ReturnType<typeof assistant.disruption>>>();
  const [review, setReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [setup, setSetup] = useState<SetupData>();
  const dictation = useDictation(`${language}-IN`, text => {
    setDescription(value => [value, text].filter(Boolean).join(" ").slice(0, 1000)); setAnalysis(undefined);
  }, {continuous: true});

  useEffect(() => {
    if (!review) return;
    let active = true;
    setupApi.load().then(value => { if (active) setSetup(value); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [review]);

  async function prepare() {
    setBusy(true); setError(""); setAnalysis(undefined);
    try {
      const value = await assistant.disruption(order.id, language, description.trim());
      setAnalysis(value); setIssue(value.kind ?? ""); setReview(true);
    } catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  return <details className="assistant-flow"><summary>{t("Report a disruption")}</summary>
    <label className="field">{t("Describe what happened")}<textarea rows={3} maxLength={1000} value={description} disabled={busy}
      onChange={event => {setDescription(event.target.value); setAnalysis(undefined); setError("");}}/></label>
    <div className="actions">
      {dictation.supported && <Button className="button--outline" disabled={busy} onClick={dictation.toggle}><Mic size={16} aria-hidden="true" />{dictation.listening ? "Stop listening" : "Use microphone"}</Button>}
      <Button disabled={busy || dictation.listening || !description.trim()} onClick={() => void prepare()}>{busy ? "Checking…" : "Prepare report with Yukti AI"}</Button>
      {!review && <Button className="button--outline" disabled={busy || !description.trim() || dictation.listening} onClick={() => setReview(true)}>{t("Review manually")}</Button>}
    </div>
    {dictation.failed && <p role="status">{t("Voice is unavailable. You can type instead.")}</p>}
    {error && <State kind="error">{error}</State>}
    {review && <WorkflowForm label="Confirm and save disruption" saved={saved} disabled={busy || dictation.listening || !description.trim()}
      run={(data, key) => request("/disruptions", {orderId: order.order_no, type: issue, details: description.trim(),
        affectedMemberId: Number(data.get("member")) || null, affectedMaterialId: Number(data.get("material")) || null}, key)}>
      <h4>{t("Review disruption report")}</h4>
      {analysis?.affected_party && <p>{t("Reported member or material")} {analysis.affected_party}</p>}
      {analysis?.unfinished_work && <p>{t("Reported unfinished work")} {analysis.unfinished_work}</p>}
      {analysis?.questions.map((question, index) => <p key={index}>{question}</p>)}
      <label className="field">{t("Issue type")}<select value={issue} required onChange={event => setIssue(event.target.value as Issue | "")}>
        <option value="" disabled>{t("Choose an issue")}</option>
        {Object.entries(issues).map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
      </select></label>
      {setup && issue === "member_unavailable" && <label className="field">{t("Affected member")}<select name="member">
        <option value="">{t("Unknown")}</option>{setup.members.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>}
      {setup && (issue === "material_shortage" || issue === "material_delay") && <label className="field">{t("Affected material")}<select name="material">
        <option value="">{t("Unknown")}</option>{setup.materials.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>}
      <label><input type="checkbox" required/> {t("I have checked the order and the report details.")}</label>
    </WorkflowForm>}
  </details>;
}
