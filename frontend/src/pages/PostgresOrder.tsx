import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { request } from "../api/client";
import { dateTime, money, workflow, type Workspace, type Options, type Collection, type PayApproval } from "../api/workflow";
import { Button, Card, Field, PageHeading, State } from "../components/ui";
import WorkflowForm from "../components/WorkflowForm";
import { CompletedOrderProfit } from "../components/OrderProfit";
import OrderAssistant from "../components/OrderAssistant";
import { useLanguage } from "../components/Language";
import { RefreshCw } from "lucide-react";

function Inspect({collection, refresh}: {collection: Collection; refresh: ()=>void}) {
  const {t} = useLanguage();
  const remaining=Number(collection.quantity)-collection.inspections.filter(i=>!i.reinspection_of_id).reduce((s,i)=>s+Number(i.accepted)+Number(i.rejected)+Number(i.rework),0);
  const rework=collection.inspections.map(i=>({id:i.id,remaining:Number(i.rework)-collection.inspections.filter(r=>r.reinspection_of_id===i.id).reduce((s,r)=>s+Number(r.accepted)+Number(r.rejected)+Number(r.rework),0)})).filter(i=>i.remaining>0);
  return <div><p>{t("Collected")} {collection.quantity} · {t("Awaiting first inspection")} {remaining}</p>
    {(remaining>0 || rework.length>0) && <WorkflowForm label="Record inspection" saved={refresh} run={(d,k)=>request(`/production/collections/${collection.id}/inspections`,{
      accepted:d.get("accepted"),rejected:d.get("rejected"),rework:d.get("rework"),reason:String(d.get("reason")||"")||null,
      reinspection_of_id:Number(d.get("previous"))||null,
    },k)}>
      <label className="field">{t("Inspection")}<select name="previous" defaultValue={remaining>0?"":String(rework[0]?.id)}>
        {remaining>0 && <option value="">{t("First inspection")} ({remaining})</option>}{rework.map(i=><option key={i.id} value={i.id}>{t("Reinspect repaired units")} ({i.remaining})</option>)}
      </select></label>
      <div className="form-grid">{["accepted","rejected","rework"].map(name=><Field key={name} label={name==="rework"?"Needs rework":name==="accepted"?"Accepted":"Rejected"} name={name} type="number" min="0" step="0.001" defaultValue="0" required/>)}</div>
      <Field label="Inspection notes (required for rejection, rework or reinspection)" name="reason" maxLength={500}/>
    </WorkflowForm>}
    <ul>{collection.inspections.map(i=><li key={i.id}>{t("Accepted")} {i.accepted} · {t("Rejected")} {i.rejected} · {t("Needs rework")} {i.rework}{i.reason && ` · ${i.reason}`}</li>)}</ul>
  </div>;
}

export default function PostgresOrder() {
  const {t, language} = useLanguage();
  const currency = (amount: string | number | undefined) => money(amount, language);
  const time = (date: string) => dateTime(date, language);
  const {orderId=""}=useParams();
  const [data,setData]=useState<Workspace>();
  const [options,setOptions]=useState<Options>();
  const [approvals,setApprovals]=useState<PayApproval[]>([]);
  const [error,setError]=useState("");
  const [refresh,setRefresh]=useState(0);
  const [loaded,setLoaded]=useState(0);
  const reload=()=>setRefresh(n=>n+1);
  useEffect(()=>{
    let active=true;
    setData(undefined); setError("");
    Promise.all([workflow.order(orderId),workflow.options(),request<PayApproval[]>("/workflow/pay-decisions")]).then(([value,choices,pay])=>{
      if(active){setData(value);setOptions(choices);setApprovals(pay);setLoaded(n=>n+1);}
    }).catch((e:Error)=>{if(active)setError(e.message);});
    return ()=>{active=false;};
  },[orderId,refresh]);
  if(!data || !options) return <><Button onClick={reload}>Refresh</Button><State kind={error?"error":"loading"}>{error||"Loading order journey…"}</State></>;
  const {order,quotes,evaluations}=data;
  const quote=quotes.filter(q=>q.order_version===order.current_version).at(-1);
  const evaluation=evaluations.filter(e=>e.snapshot.quote_revision===quote?.revision).at(-1);
  const scheduleBlocked = evaluation?.snapshot.binding.includes("no_verified_whole_stage_schedule");
  const scheduleGap = evaluation?.snapshot.schedule_gap;
  const otherIssues = evaluation ? [...evaluation.snapshot.missing, ...evaluation.snapshot.binding]
    .filter(issue => issue !== "no_verified_whole_stage_schedule") : [];
  const product=options.catalogue.find(p=>p.version_id===order.items?.[0]?.product_version_id);
  const approved=approvals.some(a=>a.task_id===product?.task_id && a.approved_at);
  const path=`/planned-orders/${order.id}`;
  const saved=()=>reload();
  return <div key={`${orderId}:${loaded}`} className="postgres-journey">
    <PageHeading title={order.customer_name} description={`${t(order.status)} · ${t("Due")} ${time(order.due_at)}`}>
      <div className="workspace-heading-tools"><Link to="/orders">{t("All orders")}</Link><Button className="button--outline" aria-label="Refresh" title="Refresh" onClick={reload}><RefreshCw size={17} aria-hidden="true"/></Button></div>
    </PageHeading>
    <p className="workflow-reference">{t("Order reference")} {order.order_no}</p>
    <nav className="actions" aria-label={t("Order steps")}><a href="#yukti-ai">Yukti AI</a><a href="#quote">{t("Price and confirm")}</a><a href="#production">{t("Production and inspection")}</a><a href="#payout">{t("Earnings and payout")}</a>{order.status !== "draft" && <a href="#order-profit">{t("Completed order profit")}</a>}</nav>
    <OrderAssistant workspace={data} quoteRevision={quote?.revision} reload={reload}/>
    <Card><h2 id="quote">{t("Price and confirm")}</h2>
      <p>{order.items?.map(i=>t("{count} units at {price} each", {count: Number(i.quantity), price: currency(i.offered_unit_price)})).join(", ")}</p>
      <p>{order.delivery_location} · {order.delivery_terms}</p>
      {order.status==="draft" && <>
        {product && order.items?.length===1 && <details><summary>{t("Edit draft details")}</summary><WorkflowForm label="Save draft changes" saved={saved} run={(d,k)=>request(path,{
          revision:order.current_version,buyer:d.get("buyer"),contact:order.customer_contact||null,
          delivery_terms:d.get("terms"),delivery_location:d.get("destination"),
          deadline:new Date(String(d.get("deadline"))).toISOString(),stock_location_id:order.planning_location_id,
          items:[{variant_id:product.variant_id,version_id:product.version_id,quantity:Number(d.get("quantity")),offered_price:d.get("price")}],
        },k,"PUT")}>
          <Field label="Buyer" name="buyer" required maxLength={200} defaultValue={order.customer_name}/>
          <Field label="Quantity" name="quantity" type="number" min="1" max="100000" step="1" required defaultValue={Number(order.items?.[0]?.quantity)}/>
          <Field label="Offered unit price (₹)" name="price" type="number" min="0" step="0.01" required defaultValue={Number(order.items?.[0]?.offered_unit_price)}/>
          <Field label="Delivery deadline (your local time)" name="deadline" type="datetime-local" required defaultValue={new Date(new Date(order.due_at).getTime()-new Date(order.due_at).getTimezoneOffset()*60000).toISOString().slice(0,16)}/>
          <Field label="Delivery destination" name="destination" required maxLength={200} defaultValue={order.delivery_location}/>
          <Field label="Delivery terms" name="terms" required maxLength={200} defaultValue={order.delivery_terms}/>
          <p>{t("Saving changes requires a new quotation and feasibility check.")}</p>
        </WorkflowForm></details>}
        <WorkflowForm label={quote?"Recalculate quotation":"Calculate quotation"} saved={saved} run={(_,key)=>request(path+"/quotes",{revision:order.current_version},key)}/>
        {quote && <>
          {quote.snapshot.lines.map((line,index)=><div key={index}>{line.production_estimate?.status==="ESTIMATE" ? <>
            <p>{t("Production cost")} {currency(line.production_estimate.total_cost)} · {t("Minimum unit price")} {currency(line.production_estimate.minimum_price)}</p>
            <p>{t("Recommended unit price")} {currency(line.production_estimate.target_price)} · {t("Expected profit")} {currency(line.production_estimate.profit)}</p>
            {line.production_estimate.below_floor && <State kind="error">The offered price is below the minimum. Edit the draft with an acceptable price.</State>}
          </> : <p>{t("Pricing needs more information.")} {line.production_estimate?.missing?.map(reason => t(reason)).join(", ") || t("Finished stock requires verified cost evidence.")}</p>}</div>)}
          <WorkflowForm label="Check feasibility" saved={saved} run={(_,key)=>request(path+"/evaluations",{quote_revision:quote.revision},key)}/>
        </>}
        {evaluation && <>
          <h3>{t(scheduleBlocked ? "No confirmed work schedule found" : evaluation.snapshot.verdict.replaceAll("_"," "))}</h3>
          <p>{t("Cash required")} {currency(evaluation.snapshot.estimated_cash_required)}{evaluation.snapshot.estimated_completion && ` · ${t("Planned completion")} ${time(evaluation.snapshot.estimated_completion)}`}</p>
          {scheduleBlocked && <>
            <p>{scheduleGap
              ? t("This order needs {required} minutes in one work window. The longest available window is {available} minutes.", {required: Number(scheduleGap.required_minutes), available: Number(scheduleGap.available_minutes)})
              : t("The planner could not fit the work into confirmed member availability before the deadline.")}</p>
            <p>{t("Try a smaller quantity or check again when more time is available.")}</p>
          </>}
          {otherIssues.length > 0 && <ul>{otherIssues.map(issue => <li key={issue}>{t(issue.replaceAll("_"," "))}</li>)}</ul>}
          {Object.entries(evaluation.snapshot.allocation_reasons).map(([key,a])=><p key={key}>{t("Required skill")} {a.required_skill || t("General")} · {t("Assigned minutes")} {a.assigned_minutes} · {t("Remaining minutes")} {a.remaining_daily_minutes} · {t("Estimated pay")} {currency(a.estimated_earnings)}</p>)}
          <details><summary>{t("Planning assumptions")}</summary><ul>{evaluation.snapshot.assumptions.map(a=><li key={a}>{t(a)}</li>)}</ul></details>
          {!approved && <p>{t("Members must approve the piece rate before confirmation. They can vote from My Work.")}</p>}
          {!approved && product && !approvals.some(a=>a.task_id===product.task_id) && <WorkflowForm label="Request group approval of piece rate" saved={saved} disabled={!options.policies.length} run={(d)=>request("/initial-pay/approvals",{task_id:product.task_id,policy_version:Number(d.get("policy"))})}>
            <p>{t("Proposed piece rate")} {currency(product.proposed_pay.rate)}</p><PolicySelect options={options}/>
          </WorkflowForm>}
          {approvals.filter(a=>a.task_id===product?.task_id&&!a.approved_at).map(a=><div key={a.id}><p>{t("Piece rate awaiting group votes")} {currency(a.terms.rate)}</p>
            {a.voters.map(v=><div key={v.member_id}><p>{v.name} · {t(v.approves===null?"Not voted":v.approves?"Approved":"Declined")}</p>
              {v.approves===null&&<AssistedVote name={v.name} saved={saved} run={(d)=>request(`/initial-pay/approvals/${a.id}/assisted-vote`,{member_id:v.member_id,approves:d.get("decision")==="yes",evidence:d.get("evidence")})}/>}
            </div>)}
          </div>)}
          <WorkflowForm label="Confirm order and reserve resources" saved={saved} disabled={evaluation.snapshot.verdict!=="PROVEN_FEASIBLE" || !approved} run={(_,key)=>request(path+"/confirm",{evaluation_revision:evaluation.revision,fingerprint:evaluation.snapshot.fingerprint},key)}>
            <label><input type="checkbox" required/> {t("I have reviewed the quotation, planned work and delivery commitment.")}</label>
          </WorkflowForm>
        </>}
      </>}
      {order.status!=="draft" && <p>{t("Members must accept their work offers before reporting production.")}</p>}
      {data.offers.map(o=><p key={o.id}>{o.member_name} · {t("{count} units at {price} each", {count: Number(o.quantity), price: currency(o.terms.rate)})} · {t(o.allocation_id?"Work accepted":"Awaiting member acceptance")} · {t("Due")} {time(o.ends_at)}</p>)}
    </Card>
    <Card><h2 id="production">{t("Production and inspection")}</h2>
      {data.progress.items.map(i=><p key={i.order_item_id}>{t("Planned")} {i.planned} · {t("Reported")} {i.reported} · {t("Collected")} {i.collected} · {t("Accepted")} {i.accepted} · {t("Rejected")} {i.rejected} · {t("Needs rework")} {i.rework_pending}</p>)}
      {data.progress.risks.map(r=><State key={r.id} kind="error">{r.reason}</State>)}
      {!data.reports.length && <p>{t("No production reports yet.")}</p>}
      {data.reports.map(r=>{
        const remaining=Number(r.quantity)-r.collections.reduce((s,c)=>s+Number(c.quantity),0);
        return <article key={r.id} className="workflow-record"><h3>{r.member_name} · {t("Reported")} {r.quantity}</h3>
          {remaining>0 && <WorkflowForm label="Record collection" saved={saved} run={(d,key)=>request(`/production/reports/${r.id}/collections`,{quantity:d.get("quantity")},key)}>
            <Field label="Quantity physically received" name="quantity" type="number" min="0.001" max={remaining} step="0.001" required defaultValue={remaining}/>
          </WorkflowForm>}
          {r.collections.map(c=><Inspect key={c.id} collection={c} refresh={saved}/>)}
        </article>;
      })}
    </Card>
    <Card><h2 id="payout">{t("Earnings and payout")}</h2>
      {data.reports.flatMap(r=>r.collections.flatMap(c=>c.inspections)).filter(i=>Number(i.accepted)>0&&!data.earnings.some(e=>e.inspection_id===i.id)).map(i=><WorkflowForm key={i.id} label={t("Verify earnings for {count} accepted units", {count: Number(i.accepted)})} saved={saved} run={()=>request(`/earnings/inspections/${i.id}/verify`,{})}/>)}
      {!data.earnings.length && <p>{t("No verified earnings yet.")}</p>}
      {data.earnings.map(e=><article className="workflow-record" key={e.id}>
        <h3>{e.member_name}</h3><p>{t("Verified")} {currency(e.amount)} · {t("Paid")} {currency(e.paid)} · {t("Outstanding")} {currency(Number(e.amount)-Number(e.paid))}</p>
        {!e.proposal_id ? <WorkflowForm label="Propose payout for group approval" saved={saved} disabled={!options.policies.length} run={d=>request("/payouts/proposals",{earning_id:e.id,policy_version:Number(d.get("policy"))})}><PolicySelect options={options}/></WorkflowForm> : <>
          <p>{t(e.approved_at?"Collectively approved":"Awaiting collective approval")}</p>
          <ul>{e.voters.map(v=><li key={v.member_id}>{v.name} · {t(v.approves===null?"Not voted":v.approves?"Approved":"Declined")}
            {!e.approved_at&&v.approves===null&&<AssistedVote name={v.name} saved={saved} run={d=>request(`/payouts/proposals/${e.proposal_id}/members/${v.member_id}/vote`,{approves:d.get("decision")==="yes",evidence:d.get("evidence")})}/>}
          </li>)}</ul>
          {!e.approved_at && <WorkflowForm label="Record collective resolution" saved={saved} run={d=>request(`/payouts/proposals/${e.proposal_id}/approve`,{resolution:d.get("resolution")})}>
            <Field label="Meeting resolution reference" name="resolution" required maxLength={500}/>
          </WorkflowForm>}
          {e.approved_at && Number(e.paid)<Number(e.amount) && <WorkflowForm label="Record external payment" saved={saved} run={(d,key)=>request(`/payouts/items/${e.item_id}/payments`,{amount:d.get("amount"),method:d.get("method"),reference:d.get("reference")},key)}>
            <Field label="Amount paid (₹)" name="amount" type="number" min="0.01" max={(Number(e.amount)-Number(e.paid)).toFixed(2)} step="0.01" required/>
            <label className="field">{t("Payment method")}<select name="method"><option value="cash">{t("Cash")}</option><option value="upi">UPI</option></select></label>
            <Field label="Receipt or transaction reference" name="reference" required maxLength={500}/>
            <label><input type="checkbox" required/> {t("I confirm this payment has already been made.")}</label>
          </WorkflowForm>}
        </>}
      </article>)}
    </Card>
    {order.status !== "draft" && <CompletedOrderProfit id={order.id}/>}
  </div>;
}

function AssistedVote({name,run,saved}:{name:string;run:(data:FormData)=>Promise<unknown>;saved:()=>void}) {
  const {t} = useLanguage();
  return <details><summary>{t("Record an assisted vote for {name}", {name})}</summary><WorkflowForm label="Record member’s vote" saved={saved} run={run}>
    <label className="field">{t("Member’s decision")}<select name="decision" required defaultValue=""><option value="" disabled>{t("Choose a decision")}</option><option value="yes">{t("Approve")}</option><option value="no">{t("Decline")}</option></select></label>
    <Field label="Member confirmation reference" name="evidence" required maxLength={500}/>
    <label><input type="checkbox" required/> {t("This is the member’s own confirmed decision.")}</label>
  </WorkflowForm></details>;
}

function PolicySelect({options}:{options:Options}) {
  const {t} = useLanguage();
  return options.policies.length ? <label className="field">{t("Group policy")}<select name="policy" required>{options.policies.map(p=><option key={p.version} value={p.version}>{t("Version {number}", {number: p.version})} · {t("At least {count} voters", {count: p.minimum_voters})} · {t("{percent}% approval", {percent: Number(p.minimum_yes_fraction)*100})}</option>)}</select></label>
    : <State kind="empty">A group voting policy and voter roster must be configured first.</State>;
}
