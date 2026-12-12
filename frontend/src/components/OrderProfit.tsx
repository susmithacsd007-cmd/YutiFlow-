import { useEffect, useState } from "react";
import { request } from "../api/client";
import { money } from "../api/workflow";
import { useLanguage } from "./Language";
import { Card, Field, State } from "./ui";
import WorkflowForm from "./WorkflowForm";
import MonthPicker, { currentMonth } from "./MonthPicker";

type Totals = {revenue: string; costs: string; profit: string};
type Actuals = {eligible: boolean; record: (Totals & {revision: number; completed_on: string}) | null};
type Monthly = Totals & {month: string; orders: number};

function Amounts({totals}: {totals: Totals}) {
  const {t, language} = useLanguage();
  return <dl className="quote-values">
    <div><dt>{t("Revenue received")}</dt><dd>{money(totals.revenue, language)}</dd></div>
    <div><dt>{t("Actual costs")}</dt><dd>{money(totals.costs, language)}</dd></div>
    <div><dt>{t("Net profit or loss")}</dt><dd>{money(totals.profit, language)}</dd></div>
  </dl>;
}

export function MonthlyOrderProfit() {
  const {t} = useLanguage();
  const [month, setMonth] = useState("");
  const [values, setValues] = useState<Monthly>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setValues(undefined); setError("");
    request<Monthly>(`/workflow/order-profit${month ? `?month=${encodeURIComponent(month)}` : ""}`)
      .then(result => {if (active) setValues(result);})
      .catch((failure: Error) => {if (active) setError(failure.message);});
    return () => {active = false;};
  }, [month]);
  return <Card className="monthly-profit">
    <div className="monthly-profit-heading">
      <h2>{t("Monthly order profit")}</h2>
      <MonthPicker value={month || values?.month || currentMonth()} onChange={setMonth}/>
    </div>
    <div className="monthly-profit-result" aria-live="polite" aria-busy={!error && !values}>
      {error && <State kind="error">{error}</State>}
      {!error && !values && <State kind="loading">Loading monthly order profit…</State>}
      {values && (values.orders > 0 ? <><Amounts totals={values}/><p className="muted">{t("Recorded completed orders")} {values.orders}</p></>
        : <p className="monthly-profit-empty">{t("No completed orders with final amounts for this month.")}</p>)}
    </div>
  </Card>;
}

export function CompletedOrderProfit({id}: {id: number}) {
  const {t} = useLanguage();
  const [actuals, setActuals] = useState<Actuals>();
  const [error, setError] = useState("");
  const path = `/planned-orders/${id}/actuals`;
  useEffect(() => {
    let active = true;
    setActuals(undefined); setError("");
    request<Actuals>(path).then(result => {if (active) setActuals(result);})
      .catch((failure: Error) => {if (active) setError(failure.message);});
    return () => {active = false;};
  }, [path]);
  const record = actuals?.record;
  return <Card>
    <h2 id="order-profit">{t("Completed order profit")}</h2>
    {error && <State kind="error">{error}</State>}
    {actuals && !actuals.eligible && <p>{t("Finish and inspect the order before recording final amounts.")}</p>}
    {record && <><p>{t("Completed on")} {record.completed_on}</p><Amounts totals={record}/></>}
    {actuals?.eligible && <details open={!record}>
      <summary>{t(record ? "Correct final amounts" : "Enter final amounts")}</summary>
      <WorkflowForm key={record?.revision ?? 0} label="Save final amounts" saved={() => {}} run={async (data, key) => {
        setActuals(await request<Actuals>(path, {revision: record?.revision ?? 0, completed_on: data.get("completed"),
          revenue: data.get("revenue"), costs: data.get("costs"), reviewed: true}, key, "PUT"));
      }}>
        <div className="form-grid">
          <Field label="Completion date" name="completed" type="date" required defaultValue={record?.completed_on}/>
          <Field label="Revenue received (₹)" name="revenue" type="number" min="0" step="0.01" required defaultValue={record?.revenue}/>
          <Field label="Total actual costs (₹)" name="costs" type="number" min="0" step="0.01" required defaultValue={record?.costs}/>
        </div>
        <label><input type="checkbox" required/> {t("Delivery is complete and I have checked the revenue and all order costs, including wages.")}</label>
      </WorkflowForm>
    </details>}
  </Card>;
}
