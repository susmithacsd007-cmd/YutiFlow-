import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { setupApi } from "../api/setup";
import { Brand } from "../components/Layout";
import { Button, Card, Chip, Field, State } from "../components/ui";

export default function Register() {
  const [registered, setRegistered] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = Object.fromEntries([...new FormData(event.currentTarget)].map(([key, value]) => [key, String(value)]));
    setBusy(true);
    setError("");
    try {
      setRegistered((await setupApi.register(body)).email);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }
  return <main className="login"><div className="login-wrap"><Brand /><Card className="login-card">
    <Chip tone="neutral">Synthetic setup</Chip>
    <h1>Register an SHG</h1>
    {registered ? <p role="status">Registered {registered}. Sign in to continue setup.</p> : <form className="login-form" onSubmit={submit}>
      <Field name="group" label="SHG name" required maxLength={120} />
      <Field name="coordinator" label="Coordinator name" required maxLength={120} />
      <Field name="email" label="Synthetic email" type="email" hint="Use a fictional address ending in .invalid." required maxLength={254} />
      <Field name="password" label="Coordinator password" type="password" autoComplete="new-password" required minLength={12} maxLength={256} />
      <details><summary>Administrative setup</summary><p className="muted">Use the code provided by your administrator for new group registration.</p>
        <Field name="setupCode" label="Setup code" type="password" required maxLength={256} onInvalid={(event) => { const details = event.currentTarget.closest("details"); if (details) details.open = true; }} /></details>
      {error && <State kind="error">{error}</State>}
      <Button type="submit" disabled={busy}>{busy ? "Registering…" : "Register SHG"}</Button>
    </form>}
    <Link to="/login" className="inline-link">Back to sign in</Link>
  </Card></div></main>;
}
