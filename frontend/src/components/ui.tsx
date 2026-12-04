import { Inbox, LoaderCircle, X, type LucideIcon } from "lucide-react";
import { useId, useRef, type ComponentProps, type ReactNode } from "react";

export function Button({ className = "", type = "button", ...props }: ComponentProps<"button">) {
  return <button type={type} className={`button ${className}`} {...props} />;
}

export function Field({ label, hint, ...props }: ComponentProps<"input"> & { label: string; hint?: string }) {
  const id = useId();
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    <input {...props} id={id} aria-describedby={hint ? `${id}-hint` : undefined} />
    {hint && <span id={`${id}-hint`}>{hint}</span>}
  </div>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{children}</section>;
}

export function PageHeading({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  return <header className="order-heading">
    <div><h1>{title}</h1>{description && <p className="muted">{description}</p>}</div>
    {children}
  </header>;
}

export function Chip({ children, tone = "green" }: { children: ReactNode; tone?: "green" | "amber" | "neutral" }) {
  return <span className={`chip chip--${tone}`}>{children}</span>;
}

export function State({ kind, children }: { kind: "loading" | "empty" | "error"; children: ReactNode }) {
  const Icon = kind === "loading" ? LoaderCircle : kind === "error" ? X : Inbox;
  return <div className={`state state--${kind}`} role={kind === "error" ? "alert" : "status"}>
    <Icon size={22} aria-hidden="true" className={kind === "loading" ? "animate-spin motion-reduce:animate-none" : ""} />
    <div>{children}</div>
  </div>;
}

export function EmptyState({ title, description, icon: Icon = Inbox, children }: {
  title: string; description: string; icon?: LucideIcon; children?: ReactNode;
}) {
  return <div className="feature-empty">
    <span className="feature-empty-icon"><Icon size={27} aria-hidden="true" /></span>
    <div><h3>{title}</h3><p>{description}</p>{children && <div className="actions">{children}</div>}</div>
  </div>;
}

export function OverviewMetrics({ label, items }: {
  label: string;
  items: { label: string; value?: string | number; icon: LucideIcon }[];
}) {
  return <dl className="feature-metrics" aria-label={label}>
    {items.map(({ label: name, value, icon: Icon }) => <div key={name}>
      <dt><Icon size={19} aria-hidden="true" />{name}</dt>
      <dd>{value ?? <><span aria-hidden="true">—</span><span className="sr-only">Not available</span></>}</dd>
    </div>)}
  </dl>;
}

export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return <State kind="error"><p>{message}</p><Button className="button--outline" onClick={onRetry}>Try again</Button></State>;
}

export function DetailDialog({ title, trigger, children }: { title: string; trigger: string; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  return <>
    <Button className="button--outline" onClick={() => dialog.current?.showModal()}>{trigger}</Button>
    <dialog ref={dialog} aria-labelledby={titleId}>
      <h2 id={titleId}>{title}</h2>
      {children}
      <form method="dialog"><Button type="submit">Close</Button></form>
    </dialog>
  </>;
}
