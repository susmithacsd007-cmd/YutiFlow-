import { useLanguage } from "./Language";
import { Inbox, LoaderCircle, X, type LucideIcon } from "lucide-react";
import { useId, useRef, type ComponentProps, type ReactNode } from "react";

export function Button({ className = "", type = "button", ...props }: ComponentProps<"button">) {
  const { t } = useLanguage();
  return <button type={type} className={`button ${className}`} {...props}
    aria-label={props["aria-label"] && t(props["aria-label"])}
    title={props.title && t(props.title)}>{typeof props.children === "string" ? t(props.children) : props.children}</button>;
}

export function Field({ label, hint, ...props }: ComponentProps<"input"> & { label: string; hint?: string }) {
  const { t } = useLanguage();
  const id = useId();
  return <div className="field">
    <label htmlFor={id}>{t(label)}</label>
    <input {...props} placeholder={props.placeholder && t(props.placeholder)} id={id} aria-describedby={hint ? `${id}-hint` : undefined} />
    {hint && <span id={`${id}-hint`}>{t(hint)}</span>}
  </div>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{children}</section>;
}

export function PageHeading({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  const { t } = useLanguage();
  return <header className="order-heading">
    <div><h1>{t(title)}</h1>{description && <p className="muted">{t(description)}</p>}</div>
    {children}
  </header>;
}

export function Chip({ children, tone = "green" }: { children: ReactNode; tone?: "green" | "amber" | "neutral" }) {
  return <span className={`chip chip--${tone}`}>{children}</span>;
}

export function State({ kind, children }: { kind: "loading" | "empty" | "error"; children: ReactNode }) {
  const { t } = useLanguage();
  const Icon = kind === "loading" ? LoaderCircle : kind === "error" ? X : Inbox;
  return <div className={`state state--${kind}`} role={kind === "error" ? "alert" : "status"}>
    <Icon size={22} aria-hidden="true" className={kind === "loading" ? "animate-spin motion-reduce:animate-none" : ""} />
    <div>{typeof children === "string" ? t(children) : children}</div>
  </div>;
}

export function EmptyState({ title, description, icon: Icon = Inbox, children }: {
  title: string; description: string; icon?: LucideIcon; children?: ReactNode;
}) {
  const { t } = useLanguage();
  return <div className="feature-empty">
    <span className="feature-empty-icon"><Icon size={27} aria-hidden="true" /></span>
    <div><h3>{t(title)}</h3><p>{t(description)}</p>{children && <div className="actions">{children}</div>}</div>
  </div>;
}

export function OverviewMetrics({ label, items }: {
  label: string;
  items: { label: string; value?: string | number; icon: LucideIcon }[];
}) {
  const { t } = useLanguage();
  return <dl className="feature-metrics" aria-label={t(label)}>
    {items.map(({ label: name, value, icon: Icon }) => <div key={name}>
      <dt><Icon size={19} aria-hidden="true" />{t(name)}</dt>
      <dd>{value ?? <><span aria-hidden="true">—</span><span className="sr-only">{t("Not available")}</span></>}</dd>
    </div>)}
  </dl>;
}

export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  const { t } = useLanguage();
  return <State kind="error"><p>{message}</p><Button className="button--outline" onClick={onRetry}>{t("Try again")}</Button></State>;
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
