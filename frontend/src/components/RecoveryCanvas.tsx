import { StatusIndicator } from "./StatusIndicator";
import { ArrowDown, Boxes, CalendarClock, ClipboardList, Maximize, Minus, Plus, Route, UsersRound, Workflow } from "lucide-react";
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { displayOrderReference } from "../api/orderContext";
import type { DisruptionDraft, Extraction, RecoveryComparison } from "../types/disruptions";
import type { Order } from "../types/orders";

type Translate = (english: string, hindi: string) => string;

function Node({ title, label, tone = "neutral", Icon, children }: {
  title: string; label: string; tone?: "neutral" | "green" | "amber";
  Icon: typeof Workflow; children: ReactNode;
}) {
  return <details className={`workflow-node workflow-node--${tone}`}>
    <summary><Icon size={19} aria-hidden="true" /><span><strong>{title}</strong><StatusIndicator tone={tone === "green" ? "safe" : tone === "amber" ? "warning" : "pending"}>{label}</StatusIndicator></span></summary>
    <div className="workflow-node-detail">{children}</div>
  </details>;
}

export default function RecoveryCanvas({ report, order, source, saved, comparison, investigation, approved, traces, busy, sample, tr }: {
  report?: DisruptionDraft; order?: Order; source?: "local" | "backend"; saved: boolean;
  comparison?: RecoveryComparison; investigation?: Extraction["investigation"];
  approved: boolean; traces: string[]; busy: boolean; sample: boolean; tr: Translate;
}) {
  const [zoom, setZoom] = useState(1);
  const viewport = useRef<HTMLDivElement>(null);
  const pan = useRef<{ x: number; y: number; left: number; top: number } | undefined>(undefined);
  const pending = tr("Awaiting check", "जाँच बाकी");
  const options = comparison ?? investigation?.simulate_recovery;
  const resources = options?.resources ?? investigation?.get_resource_state;
  const progress = options?.order ?? investigation?.get_order_state;
  const affected = options?.affectedOrders ?? investigation?.get_affected_orders;
  const stockWarning = resources?.materials.some(item => item.verifiedFree <= 0);
  const capacityWarning = resources && resources.confirmedUnassignedHours <= 0;
  const date = (value: string) => new Date(value).toLocaleDateString();
  const next = <ArrowDown className="workflow-arrow" size={23} aria-hidden="true" />;
  const issue = report?.type === "material_delay" ? tr("Material delay", "सामग्री में देरी")
    : report?.type === "member_unavailable" ? tr("Member unavailable", "सदस्य अनुपलब्ध")
      : tr("Issue for review", "समस्या जाँचें");
  useEffect(() => { viewport.current?.scrollTo(0, 0); }, [report?.details]);

  function startPan(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "mouse" || event.button !== 0 || (event.target as HTMLElement).closest(".workflow-node, button, a")) return;
    pan.current = { x: event.clientX, y: event.clientY, left: event.currentTarget.scrollLeft, top: event.currentTarget.scrollTop };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  return <section aria-label={tr("Recovery workflow", "रिकवरी क्रम")} className="workflow-canvas" aria-busy={busy}>
    <div className="workflow-top">
      <h2><Workflow size={20} aria-hidden="true" /> {tr("Recovery workflow", "रिकवरी क्रम")}</h2>
      <StatusIndicator tone={approved ? "safe" : "pending"}>{approved ? tr("Approved", "मंज़ूर") : busy ? tr("Checking report…", "रिपोर्ट की जाँच…")
        : comparison ? tr("Ready for review", "समीक्षा के लिए तैयार") : saved ? tr("Report saved", "रिपोर्ट सहेजी गई")
          : report ? tr("Review report", "रिपोर्ट जाँचें") : tr("Waiting for a report", "रिपोर्ट की प्रतीक्षा")}</StatusIndicator>
    </div>
    {!report ? <div className="workflow-empty">
      <span className="workflow-illustration" aria-hidden="true"><Workflow size={43} strokeWidth={1.35} /></span>
      <h3>{tr("What changed?", "क्या बदला?")}</h3>
      <p>{tr("Describe the problem below. Yukti AI will organize the report and show which checks have run.", "नीचे समस्या बताएँ। युक्ति AI रिपोर्ट और पूरी हुई जाँचें दिखाएगा।")}</p>
    </div> : <>
      <div ref={viewport} className="workflow-viewport" tabIndex={0}
        aria-label={tr("Scrollable workflow diagram", "स्क्रॉल करने योग्य रिकवरी क्रम")}
        onPointerDown={startPan} onPointerUp={() => { pan.current = undefined; }}
        onLostPointerCapture={() => { pan.current = undefined; }}
        onPointerMove={event => {
          if (!pan.current) return;
          const { x, y, left, top } = pan.current;
          event.currentTarget.scrollLeft = left - (event.clientX - x);
          event.currentTarget.scrollTop = top - (event.clientY - y);
        }}>
        <div className="workflow-graph" style={{ zoom }}>
          <Node title={tr("Reported problem", "बताई गई समस्या")}
            label={issue}
            Icon={ClipboardList}>
            <p>{displayOrderReference(report.details)}</p>
            <p className="muted">{source === "backend" ? tr("AI preview returned", "AI पूर्वावलोकन मिला") : tr("Built-in check", "स्थानीय जाँच")}</p>
            {traces.length > 0 && <ul>{traces.map(trace => <li key={trace}>{trace}</li>)}</ul>}
          </Node>
          {next}
          <Node title={tr("Affected order", "प्रभावित ऑर्डर")} Icon={Route} tone={order ? "green" : "amber"}
            label={order ? displayOrderReference(order.id) : tr("Choose an order", "ऑर्डर चुनें")}>
            {order ? <p>{order.customer} · {tr("Due", "देय")} {date(order.deadline)}</p>
              : <p>{tr("Select the affected order in the composer.", "नीचे प्रभावित ऑर्डर चुनें।")}</p>}
            {Boolean(affected?.length) && <p>{tr("Reported affected orders", "प्रभावित ऑर्डर")}: {affected?.map(displayOrderReference).join(", ")}</p>}
          </Node>
          <div className="workflow-fork" aria-hidden="true"><span /><span /><span /></div>
          <div className="workflow-branches">
            <Node title={tr("Materials", "सामग्री")} Icon={Boxes} tone={resources?.materials.length ? stockWarning ? "amber" : "green" : "neutral"}
              label={resources ? stockWarning ? tr("Stock gap found", "स्टॉक कम है") : tr("Stock snapshot returned", "स्टॉक की जानकारी मिली") : pending}>
              {resources?.materials.length ? <ul>{resources.materials.map(item =>
                <li key={item.materialId}>#{item.materialId} · {item.verifiedFree} {item.unit} {tr("verified free", "सत्यापित उपलब्ध")}</li>)}</ul>
                : <p>{resources ? tr("No material lines were returned.", "सामग्री की जानकारी नहीं मिली।") : pending}</p>}
            </Node>
            <Node title={tr("Workforce", "कार्यबल")} Icon={UsersRound} tone={resources ? capacityWarning ? "amber" : "green" : "neutral"}
              label={resources ? `${resources.confirmedUnassignedHours} ${tr("unassigned hours", "बिना आवंटन के घंटे")}` : pending}>
              <p>{resources ? `${resources.confirmedWindows} ${tr("confirmed work windows. Task feasibility needs verification.", "पुष्टि की गई कार्य अवधियाँ। काम की व्यवहार्यता की जाँच बाकी है।")}` : pending}</p>
            </Node>
            <Node title={tr("Progress and deadline", "प्रगति और समय सीमा")} Icon={CalendarClock}
              label={progress ? tr("Delivery feasibility unverified", "डिलीवरी की व्यवहार्यता असत्यापित") : order ? tr("Saved order data", "सहेजी गई जानकारी") : pending}
              tone={progress ? "amber" : "neutral"}>
              <p>{progress ? `${progress.accepted} ${tr("accepted", "स्वीकृत")} · ${date(progress.dueAt)}`
                : order ? `${order.accepted} ${tr("accepted", "स्वीकृत")} · ${date(order.deadline)}` : pending}</p>
            </Node>
          </div>
          <div className="workflow-fork workflow-merge" aria-hidden="true"><span /><span /><span /></div>
          <Node title={tr("Recovery options", "रिकवरी विकल्प")} Icon={Workflow}
            label={comparison ? tr("Backend comparison returned", "तुलना मिली") : options ? tr("Preliminary options", "शुरुआती विकल्प") : saved && sample ? tr("Sample options only", "केवल नमूना विकल्प") : pending}
            tone={comparison ? "green" : options ? "amber" : "neutral"}>
            <p>{options ? `${options.options.length} ${tr("options returned.", "विकल्प मिले।")}`
              : tr("Resource checks and options depend on a backend response.", "संसाधनों की जाँच और विकल्प बैकएंड के जवाब पर निर्भर हैं।")}</p>
            {Boolean(options?.limitingResources.length) &&
              <ul>{options?.limitingResources.map(limit => <li key={limit}>{displayOrderReference(limit)}</li>)}</ul>}
          </Node>
          {next}
          <Node title={tr("Coordinator decision", "समन्वयक का निर्णय")} Icon={ClipboardList}
            label={approved ? tr("Approval saved", "मंज़ूरी सहेजी गई") : comparison ? tr("Review proposed deadline", "प्रस्तावित समय सीमा देखें") : pending}
            tone={approved ? "green" : comparison ? "amber" : "neutral"}>
            {comparison && <p><strong>{tr("Proposed deadline", "प्रस्तावित समय सीमा")}: {date(comparison.proposedDueAt)}</strong></p>}
            <p>{comparison ? tr("The deadline change requires customer agreement and coordinator approval.", "समय सीमा बदलने के लिए ग्राहक की सहमति और समन्वयक की मंज़ूरी चाहिए।")
              : tr("Review a returned plan before approving any changes.", "बदलाव मंज़ूर करने से पहले मिले प्लान की समीक्षा करें।")}</p>
          </Node>
        </div>
      </div>
      <div className="workflow-controls" aria-label={tr("Canvas controls", "कैनवास नियंत्रण")}>
        <button type="button" aria-label={tr("Zoom out", "छोटा करें")} disabled={zoom <= .75} onClick={() => setZoom(value => Math.max(.75, value - .125))}><Minus size={17} /></button>
        <output>{Math.round(zoom * 100)}%</output>
        <button type="button" aria-label={tr("Zoom in", "बड़ा करें")} disabled={zoom >= 1.5} onClick={() => setZoom(value => Math.min(1.5, value + .125))}><Plus size={17} /></button>
        <button type="button" aria-label={tr("Reset canvas view", "कैनवास रीसेट करें")} onClick={() => {
          setZoom(1); viewport.current?.scrollTo(0, 0);
        }}><Maximize size={17} /></button>
      </div>
    </>}
  </section>;
}
