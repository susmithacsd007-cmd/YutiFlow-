import { useState } from "react";
import { Sparkles } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { assistant, type OrderReview, type Pricing } from "../api/assistant";
import { dateTime, money, type Workspace } from "../api/workflow";
import AssistantExplanation from "./AssistantExplanation";
import OrderRecovery from "./OrderRecovery";
import { useLanguage } from "./Language";
import { Button, Card, State } from "./ui";

const costs: [string, keyof Pick<Pricing, "materials" | "labour" | "overhead" | "packaging" | "delivery" | "rework" | "fees" | "total_cost" | "minimum_price" | "target_price" | "offered_price" | "profit">][] = [
  ["Materials", "materials"], ["Labour", "labour"], ["Overheads", "overhead"], ["Packaging", "packaging"],
  ["Delivery", "delivery"], ["Rework allowance", "rework"], ["Fees", "fees"], ["Production cost", "total_cost"],
  ["Minimum unit price", "minimum_price"], ["Recommended unit price", "target_price"],
  ["Offered unit price (₹)", "offered_price"], ["Expected profit", "profit"],
];

export default function OrderAssistant({workspace, quoteRevision, reload}: {
  workspace: Workspace; quoteRevision?: number; reload: () => void;
}) {
  const {t} = useLanguage();
  const {hash} = useLocation();
  const navigate = useNavigate();
  const recoveryOpen = hash === "#recovery";
  const canRecover = ["confirmed", "in_production", "ready"].includes(workspace.order.status);
  return <Card className="order-assistant">
    <h2 id="yukti-ai" className="assistant-heading"><Sparkles size={19} aria-hidden="true" /> Yukti AI</h2>
    {canRecover && <div className="actions" aria-label={t("Yukti AI workflows")}>
      <Button className={recoveryOpen ? "button--outline" : ""} aria-pressed={!recoveryOpen} onClick={() => navigate({hash: "#yukti-ai"}, {replace: true})}>{t("Order review")}</Button>
      <Button className={recoveryOpen ? "" : "button--outline"} aria-pressed={recoveryOpen} onClick={() => navigate({hash: "#recovery"}, {replace: true})}>{t("Disruptions and recovery")}</Button>
    </div>}
    {recoveryOpen && canRecover ? <OrderRecovery workspace={workspace} reload={reload}/>
      : <Review orderId={workspace.order.id} draft={workspace.order.status === "draft"} quoteRevision={quoteRevision} />}
  </Card>;
}

function Review({orderId, draft, quoteRevision}: {orderId: number; draft: boolean; quoteRevision?: number}) {
  const {t, language} = useLanguage();
  const [answer, setAnswer] = useState<OrderReview>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function review() {
    setError(""); setAnswer(undefined); setBusy(true);
    try { setAnswer(await assistant.review(orderId, language, draft ? quoteRevision : undefined)); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  if (draft && quoteRevision === undefined) return <p>{t("Calculate a quotation to review costs, stock, cash and workload with Yukti AI.")} <a href="#quote">{t("Go to quotation")}</a></p>;
  return <div className="assistant-flow">
    <div className="actions"><Button className="button--outline" onClick={() => void review()} disabled={busy}>
      {busy ? "Checking…" : draft ? "Review price, feasibility and workload" : "Explain progress and quality risks"}
    </Button></div>
    {error && <State kind="error">{error}</State>}
    {answer && <><AssistantExplanation answer={answer}/><OrderEvidence answer={answer}/></>}
  </div>;
}

function OrderEvidence({answer}: {answer: OrderReview}) {
  const {t, language} = useLanguage();
  const {quote, feasibility, workload, materials, progress} = answer.evidence;
  const localMoney = (value: string | number | undefined) => money(value, language);
  const number = new Intl.NumberFormat(`${language}-IN`, {maximumFractionDigits: 4});
  const percent = new Intl.NumberFormat(`${language}-IN`, {style: "percent", maximumFractionDigits: 1});
  const warnings = new Set([...(feasibility?.binding ?? []), ...(feasibility?.missing ?? [])]);
  return <div className="assistant-flow">
    {quote && <section><h3>{t("Quotation breakdown")}</h3><p>{t("Order value")} {localMoney(quote.order_value)}</p>
      {quote.lines.map(({estimate, finished_goods_cost_known}, index) => <div key={index}>
        {estimate.status === "ESTIMATE" && <dl className="assistant-metrics">
          {costs.filter(([, key]) => estimate[key] !== undefined && (finished_goods_cost_known || key !== "profit")).map(([label, key]) =>
            <div key={key}><dt>{t(label)}</dt><dd>{localMoney(estimate[key])}</dd></div>)}
          {finished_goods_cost_known && estimate.margin != null && <div><dt>{t("Expected profit margin")}</dt><dd>{percent.format(Number(estimate.margin))}</dd></div>}
        </dl>}
        {estimate.below_floor && <State kind="error">The offered price is below the minimum.</State>}
        {estimate.missing?.length ? <p>{t("Pricing needs more information.")} {estimate.missing.map(issue => t(issue)).join(", ")}</p> : null}
        {!finished_goods_cost_known && <p>{t("Existing finished stock lacks verified cost. Total order profit is unavailable.")}</p>}
      </div>)}
    </section>}
    {feasibility && <section><h3>{t("Latest feasibility check")}</h3><p><strong>{t(feasibility.verdict.replaceAll("_", " "))}</strong></p>
      <p>{t("Cash required")} {localMoney(feasibility.estimated_cash_required)}{feasibility.cash_trough !== null && <> · {t("Lowest projected cash balance")} {localMoney(feasibility.cash_trough)}</>}</p>
      <p>{t("Delivery deadline")} {dateTime(answer.evidence.deadline, language)}{feasibility.estimated_completion && <> · {t("Planned completion")} {dateTime(feasibility.estimated_completion, language)}</>}</p>
      {feasibility.schedule_gap && <p>{t("This order needs {required} minutes in one work window. The longest available window is {available} minutes.", {
        required: Number(feasibility.schedule_gap.required_minutes), available: Number(feasibility.schedule_gap.available_minutes),
      })}</p>}
      {warnings.size > 0 && <ul>{[...warnings].map(issue => <li key={issue}>{t(issue.replaceAll("_", " "))}</li>)}</ul>}
    </section>}
    {!!materials?.length && <div className="inventory-table-scroll"><table className="inventory-table assistant-table">
      <caption>{t("Material coverage by the deadline")}</caption>
      <thead><tr>{["Materials", "Required", "Verified stock"].map(label => <th scope="col" key={label}>{t(label)}</th>)}</tr></thead>
      <tbody>{materials.map((item, index) => <tr key={index}><th scope="row">{item.name}</th>
        <td>{number.format(Number(item.required))} {item.unit}</td>
        <td>{item.stock_status === "OK" ? `${number.format(Number(item.verified))} ${item.unit}` : t("Stock availability needs verification")}</td>
      </tr>)}</tbody></table></div>}
    {!!workload?.length && <section><h3>{t("Proposed workload")}</h3><ul>{workload.map((slot, index) => <li key={index}>
      {t("Required skill")} {slot.required_skill || t("General")} · {t("Assigned minutes")} {slot.assigned_minutes} · {t("Remaining minutes")} {slot.remaining_daily_minutes} · {t("Estimated pay")} {localMoney(slot.estimated_earnings)}
    </li>)}</ul><p>{t("Members must accept their work offers before reporting production.")}</p></section>}
    {answer.evidence.status !== "draft" && <section><h3>{t("Verified production and rework")}</h3>
      {progress.items.map(item => <p key={item.order_item_id}>{t("Planned")} {item.planned} · {t("Reported")} {item.reported} · {t("Accepted")} {item.accepted} · {t("Rejected")} {item.rejected} · {t("Needs rework")} {item.rework_pending}</p>)}
      {progress.risks.length > 0 && <ul>{progress.risks.map((risk, index) => <li key={index}>{t(risk.reason)}</li>)}</ul>}
      {progress.missing_risk_evidence.length > 0 && <p>{t("Some risk checks need more evidence.")} {progress.missing_risk_evidence.join(", ")}</p>}
      <a href="#production">{t("Review inspection and production records")}</a>
    </section>}
  </div>;
}
