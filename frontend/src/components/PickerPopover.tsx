import { useEffect, useId, useRef, useState, type ReactNode } from "react";

export default function PickerPopover({label, trigger, children, className = ""}: {
  label: string;
  trigger: ReactNode;
  children: (close: () => void) => ReactNode;
  className?: string;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  function close() {
    setOpen(false);
    button.current?.focus();
  }

  useEffect(() => {
    if (!open) return;
    const initial = panel.current?.querySelector<HTMLElement>("[data-picker-focus]")
      ?? panel.current?.querySelector<HTMLElement>("button:not(:disabled)");
    initial?.focus({preventScroll: true});
    function dismiss(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);

  return <div className={`picker ${className}`} ref={root} onBlur={event => {
    if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }} onKeyDown={event => {
    if (open && event.key === "Escape") {event.preventDefault(); event.stopPropagation(); close();}
  }}>
    <button className="picker-trigger" type="button" ref={button} aria-haspopup="dialog" aria-expanded={open}
      aria-controls={open ? id : undefined} onClick={() => setOpen(value => !value)}>{trigger}</button>
    {open && <div className="picker-panel" ref={panel} id={id} role="dialog" aria-label={label}>{children(close)}</div>}
  </div>;
}
