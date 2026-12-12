import { useEffect, useState } from "react";
import { request } from "../api/client";
import { assistant, recoveryApi, type AssistantAnswer, type MemberRecovery } from "../api/assistant";
import { dateTime, money, type Amount, type PayApproval } from "../api/workflow";
import type { Coordinator } from "../types/auth";
import { Button, Card, Field, PageHeading, State } from "../components/ui";
import { useLanguage } from "../components/Language";
import { RefreshCw } from "lucide-react";
import WorkflowForm from "../components/WorkflowForm";
import WorkspaceFrame from "../components/WorkspaceFrame";
import AssistantExplanation from "../components/AssistantExplanation";

type Offer = {id:number; task:string; quantity:Amount; rate:string; expected_earnings:Amount; deadline:string};
type Task = {id:number; stage:string; assigned_quantity:string; task_deadline:string; expected_earnings:string; instructions:string[]; status:string; work_date:string; today:string};
type Batch = {allocation_id:number; batch_id:number; remaining:string};
type Statement = {expected:string;verified:string;paid:string;outstanding:string;
  payments:{id:number;amount:string;method:string;reference:string;occurred_at:string;reverses_id:number|null;response:{decision:string}|null}[]};
type Ballot = {id:number;approved_at:string|null;own_vote:boolean|null;items:{member_name:string;amount:string}[]};
type History = {id:number;allocation_id:number;quantity:Amount;collected:Amount;accepted:Amount};
type MemberData = {offers:Offer[];tasks:Task[];batches:Batch[];statement:Statement;pay:PayApproval[];ballots:Ballot[];history:History[]};

export default function PostgresMember({member,signOut}:{member:Coordinator;signOut:()=>Promise<void>}) {
  const {t, language} = useLanguage();
  const currency = (amount: Amount) => money(amount, language);
  const time = (value: string) => dateTime(value, language);
  const [data,setData]=useState<MemberData>();
  const [error,setError]=useState("");
  const [revision,setRevision]=useState(0);
  const refresh=()=>setRevision(n=>n+1);
  useEffect(()=>{
    let active=true;setData(undefined);setError("");
    Promise.all([request<Offer[]>("/me/work-offers"),request<Task[]>("/me/work?period=history"),request<Batch[]>("/me/work-batches"),
      request<Statement>("/me/earnings"),request<PayApproval[]>("/me/pay-decisions"),request<Ballot[]>("/me/payout-ballots"),request<History[]>("/me/production")])
      .then(([offers,tasks,batches,statement,pay,ballots,history])=>{if(active)setData({offers,tasks,batches,statement,pay,ballots,history});})
      .catch((e:Error)=>{if(active)setError(e.message);});
    return ()=>{active=false;};
  },[revision]);
  return <WorkspaceFrame mainClassName="postgres-journey" name={member.name} signOut={signOut}>
    <PageHeading title="My work and earnings"><Button className="button--outline corner-refresh" aria-label="Refresh" title="Refresh" onClick={refresh}><RefreshCw size={17} aria-hidden="true"/></Button></PageHeading>
    {error && <State kind="error">{error}</State>}{!data&&!error&&<State kind="loading">Loading your private work and earnings…</State>}
    {data && <div key={revision}>
      <RecoveryReviews refresh={refresh}/>
      <Card><h2>{t("Group decisions")}</h2>
        {data.pay.filter(p=>!p.approved_at).map(p=><article className="workflow-record" key={p.id}><h3>{p.product} · {p.task}</h3><p>{t("Proposed piece rate")} {currency(p.terms.rate)}</p>
          <Vote ownVote={p.own_vote} path={`/me/initial-pay/approvals/${p.id}/vote`} refresh={refresh}/>
        </article>)}
        {data.ballots.filter(p=>!p.approved_at).map(p=><article className="workflow-record" key={p.id}><h3>{t("Payout proposal")} {p.id}</h3>
          <ul>{p.items.map((i,n)=><li key={n}>{i.member_name} · {currency(i.amount)}</li>)}</ul>
          <Vote ownVote={p.own_vote} path={`/me/payouts/proposals/${p.id}/vote`} refresh={refresh}/>
        </article>)}
        {!data.pay.some(p=>!p.approved_at)&&!data.ballots.some(p=>!p.approved_at)&&<p>{t("No pending group decisions.")}</p>}
      </Card>
      <Card><h2>{t("Work offers")}</h2>{!data.offers.length&&<p>{t("No pending work offers.")}</p>}
        {data.offers.map(o=><article key={o.id} className="workflow-record"><h3>{o.task}</h3><p>{t("{count} units at {price} each", {count: Number(o.quantity), price: currency(o.rate)})} · {t("Expected pay")} {currency(o.expected_earnings)} · {t("Due")} {time(o.deadline)}</p>
          <WorkflowForm label="Accept this work" saved={refresh} run={()=>request(`/me/work-offers/${o.id}/accept`,{})}><label><input type="checkbox" required/> {t("I agree to this quantity, deadline and pay.")}</label></WorkflowForm>
          <p>{t("Contact your coordinator if you cannot accept the work.")}</p>
        </article>)}
      </Card>
      <Card><h2>{t("Assigned work")}</h2>{!data.tasks.length&&<p>{t("No assigned work yet.")}</p>}
        {data.tasks.map(task=>{const batch=data.batches.find(b=>b.allocation_id===task.id);return <article key={task.id} className="workflow-record"><h3>{task.stage}</h3>
          <p>{t("Quantity")} {task.assigned_quantity} · {t(task.status)} · {t("Due")} {time(task.task_deadline)} · {t("Expected pay")} {currency(task.expected_earnings)}</p>
          <ul>{task.instructions.map((i,n)=><li key={n}>{i}</li>)}</ul>
          {batch&&Number(batch.remaining)>0&&<WorkflowForm label="Report completed quantity" saved={refresh} run={(d,k)=>request(`/me/work/${task.id}/production`,{batch_id:batch.batch_id,mode:"incremental",quantity:d.get("quantity")},k)}>
            <Field label={t("Completed units ({count} remaining to report)", {count: Number(batch.remaining)})} name="quantity" type="number" min="0.001" max={batch.remaining} step="0.001" required/>
          </WorkflowForm>}
          {["planned", "active"].includes(task.status) && task.work_date >= task.today && batch && Number(batch.remaining) > 0 && <details>
            <summary>{t("Report that you are unavailable")}</summary>
            <WorkflowForm label="Send availability update" saved={refresh} run={d => request(`/me/work/${task.id}/unavailable`, {reference: d.get("reference")})}>
              <p>{t("This marks you unavailable for new work on this date. Your current assignment stays in place until an approved recovery.")}</p>
              <Field name="reference" label="Availability note" required maxLength={500}/>
              <label><input type="checkbox" required/> {t("I am unavailable on this work date.")}</label>
            </WorkflowForm>
          </details>}
          {data.history.filter(h=>h.allocation_id===task.id).map(h=><p key={h.id}>{t("Reported")} {h.quantity} · {t("Collected")} {h.collected} · {t("Accepted")} {h.accepted}</p>)}
        </article>;})}
      </Card>
      <Card><h2>{t("My earnings")}</h2><p>{t("Expected")} {currency(data.statement.expected)} · {t("Verified")} {currency(data.statement.verified)} · {t("Paid")} {currency(data.statement.paid)} · {t("Outstanding")} {currency(data.statement.outstanding)}</p>
        <p>{t("Expected pay is an estimate. Verified earnings come from inspected, accepted work.")}</p>
        <EarningsExplanation/>
        {!data.statement.payments.length&&<p>{t("No payments recorded.")}</p>}
        {data.statement.payments.map(p=><article key={p.id} className="workflow-record"><h3>{currency(p.amount)} · {p.method === "cash" ? t("Cash") : "UPI"}</h3><p>{p.reference} · {time(p.occurred_at)}</p>
          {p.reverses_id ? <p>{t("Payment reversal")}</p> : p.response ? <p>{t("Your response")} · {t(p.response.decision)}</p> : <WorkflowForm label="Save payment response" saved={refresh} run={d=>request(`/me/payments/${p.id}/response`,{decision:d.get("decision"),evidence:String(d.get("evidence")||"")||null})}>
            <label className="field">{t("Response")}<select name="decision" required defaultValue=""><option value="" disabled>{t("Choose a decision")}</option><option value="acknowledged">{t("I received this payment")}</option><option value="disputed">{t("There is a problem with this payment")}</option></select></label>
            <Field label="Details (required for a dispute)" name="evidence" maxLength={500}/>
          </WorkflowForm>}
        </article>)}
      </Card>
    </div>}
  </WorkspaceFrame>;
}

function RecoveryReviews({refresh}: {refresh: () => void}) {
  const {t, language} = useLanguage();
  const [reviews, setReviews] = useState<MemberRecovery[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    recoveryApi.myReviews().then(value => { if (active) setReviews(value); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, []);
  if (!reviews.length && !error) return null;
  return <Card><h2>{t("Recovery requests")}</h2>
    {error && <State kind="error">{error}</State>}
    {reviews.map(option => <article key={option.id} className="workflow-record">
      <h3>{t(option.withdrawal ? "Release your unfinished work" : "Take on replacement work")}</h3>
      <p>{t("Order reference")} {option.order_no}</p>
      <p>{t("Quantity")} {option.quantity} · {t("Agreed piece rate")} {money(option.rate, language)}</p>
      <p>{t("Planned start")} {dateTime(option.starts_at, language)} · {t("Planned completion")} {dateTime(option.completion, language)}</p>
      {option.consented ? <p>{t("You consented. Waiting for coordinator approval.")}</p>
        : <WorkflowForm label="Give my consent" saved={refresh} run={() => recoveryApi.consent(option.id)}>
          <label><input type="checkbox" required/> {t("I agree to this recovery option on the terms shown.")}</label>
        </WorkflowForm>}
    </article>)}
  </Card>;
}

function EarningsExplanation() {
  const {t, language} = useLanguage();
  const [answer, setAnswer] = useState<AssistantAnswer>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function explain() {
    setBusy(true); setError(""); setAnswer(undefined);
    try { setAnswer(await assistant.earnings(language)); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }
  return <div className="assistant-flow">
    <div className="actions"><Button className="button--outline" disabled={busy} onClick={() => void explain()}>{busy ? "Checking…" : "Explain my earnings with Yukti AI"}</Button></div>
    {error && <State kind="error">{t(error)}</State>}
    {answer && <AssistantExplanation answer={answer}/>}
  </div>;
}

function Vote({ownVote,path,refresh}:{ownVote:boolean|null;path:string;refresh:()=>void}) {
  const {t} = useLanguage();
  return ownVote!==null ? <p>{t("Your vote")} · {t(ownVote?"Approved":"Declined")}</p> : <WorkflowForm label="Submit my vote" saved={refresh} run={d=>request(path,{approves:d.get("decision")==="yes"})}>
    <label className="field">{t("Your decision")}<select name="decision" required defaultValue=""><option value="" disabled>{t("Choose a decision")}</option><option value="yes">{t("Approve")}</option><option value="no">{t("Decline")}</option></select></label>
    <label><input type="checkbox" required/> {t("I have reviewed this decision. My recorded vote cannot be changed.")}</label>
  </WorkflowForm>;
}
