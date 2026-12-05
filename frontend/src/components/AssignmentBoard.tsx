import { ArrowRight, CalendarClock, CircleCheck, CircleMinus, Clock3, Play } from "lucide-react";
import { Link } from "react-router-dom";
import { displayOrderReference, withOrder } from "../api/orderContext";
import { dateTimeLabel } from "./orderDisplay";

export interface WorkAssignment {
  id: number; orderId: string; memberName: string; task: string; quantity: number; hours: number;
  startsAt: string; endsAt: string; status: string;
}

type Progress = { id: number; assigned: number; reported: number; legacyReported: number; handoverDue: string | null };

const columns = [
  { status: "planned", label: "Planned", Icon: CalendarClock },
  { status: "active", label: "In progress", Icon: Play },
  { status: "completed", label: "Completed", Icon: CircleCheck },
  { status: "cancelled", label: "Cancelled", Icon: CircleMinus },
] as const;

export function AssignmentBoard({ assignments, progress, onReview }: {
  assignments: WorkAssignment[]; progress: Progress[]; onReview: (id: number) => void;
}) {
  const progressById = new Map(progress.map(item => [item.id, item]));
  const other = assignments.filter(item => !columns.some(column => column.status === item.status));
  const lanes = columns.map(column => ({
    ...column, items: assignments.filter(item => item.status === column.status),
  }));
  return <>
    <p className="muted assignment-board-note">Assignments are grouped by saved status. Open an assignment to review or record work.</p>
    <div className="assignment-board" aria-label="Assignments by status">
      {[...lanes, ...(other.length ? [{ status: "unknown", label: "Status unavailable", Icon: Clock3, items: other }] : [])]
        .map(({ status, label, Icon, items }) => <section key={status} className="assignment-lane" aria-labelledby={`lane-${status}`}>
          <header><h3 id={`lane-${status}`}><Icon size={18} aria-hidden="true" />{label}</h3><span aria-label={items.length + " assignments"}>{items.length}</span></header>
          {items.length ? <ul>{items.map(item => {
            const record = progressById.get(item.id);
            const canUpdate = record && (status === "planned" || status === "active");
            const reference = displayOrderReference(item.orderId);
            return <li key={item.id} className="assignment-card">
              <h4>{item.task}</h4>
              <p>{item.memberName}</p>
              <Link className="inline-link assignment-order-link" to={`/orders/${encodeURIComponent(item.orderId)}`}>{reference}</Link>
              {record ? <>
                <p className="muted">{record.reported + record.legacyReported} of {record.assigned} units reported</p>
                {record.handoverDue && <p className="muted">Handover due {dateTimeLabel(record.handoverDue)}</p>}
              </> : <p className="muted">{item.quantity} units assigned · {item.hours} h</p>}
              {canUpdate ? <Link className="button button--outline" to={withOrder("/work", item.orderId) + `#production-assignment-${item.id}`}
                aria-label={`Update work for ${item.task}, ${item.memberName}`}>Update work <ArrowRight size={15} aria-hidden="true" /></Link>
                : <button type="button" className="button button--outline" onClick={() => onReview(item.id)}
                  aria-label={`Review assignment for ${item.task}, ${item.memberName}`}>Review assignment <ArrowRight size={15} aria-hidden="true" /></button>}
            </li>;
          })}</ul> : <p className="muted assignment-lane-empty">No assignments</p>}
        </section>)}
    </div>
  </>;
}
