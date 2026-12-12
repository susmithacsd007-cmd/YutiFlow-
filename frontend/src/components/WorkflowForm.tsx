import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, retryKey } from "../api/client";
import { Button, State } from "./ui";
import { useLanguage } from "./Language";

/** Keep a payload-bound retry key after failures; clear the form only after success. */
export default function WorkflowForm({label, children, run, saved, disabled = false}: {
  label: string; children?: ReactNode; run: (data: FormData, key: string) => Promise<unknown>;
  saved: () => void | Promise<void>; disabled?: boolean;
}) {
  const keys = useRef(retryKey());
  const {t} = useLanguage();
  const locked = useRef(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [done,setDone] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (locked.current || disabled) return;
    locked.current = true; setBusy(true); setError(""); setDone(false);
    const form = event.currentTarget;
    const data = new FormData(form);
    try {
      await run(data,keys.current([...data.entries()]));
      // A successful action must never be silently repeated if refreshing fails.
      setDone(true); form.reset(); keys.current = retryKey();
      await saved();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : "Could not save.";
      setError(failure instanceof ApiError && failure.status === 409
        ? `${t(message)} ${t("Refresh and review the latest details before trying again.")}` : message);
    } finally { locked.current = false; setBusy(false); }
  }
  return <form onSubmit={submit} className="workflow-action">
    <fieldset disabled={busy || disabled || done}>{children}<Button type="submit">{busy ? "Saving…" : label}</Button></fieldset>
    {done && <p role="status">{t("Saved.")}</p>}
    {error && <State kind="error">{error}</State>}
  </form>;
}
