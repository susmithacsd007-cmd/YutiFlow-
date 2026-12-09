import { LanguagePicker, useLanguage } from "../components/Language";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { auth } from "../api/auth";
import { isLive } from "../api/client";
import { Brand } from "../components/Layout";
import { Button, Card, Field, State } from "../components/ui";
import { demoCredentials } from "../mocks/demo";
import type { Coordinator } from "../types/auth";

export default function Login({ onSignIn, sessionNotice }: { onSignIn: (coordinator: Coordinator) => void; sessionNotice: string }) {
  const { t } = useLanguage();
  const [email, setEmail] = useState(isLive ? "" : demoCredentials.email);
  const [password, setPassword] = useState(isLive ? "" : demoCredentials.password);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignIn(await auth.signIn({ email, password }));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  return <main className="login login--entry">
    <div className="login-wrap">
      <div className="login-brand"><Brand />
        <p>Orders, work and payments for your self-help group.</p>
      </div>
      <Card className="login-card">
        <div className="spread"><LanguagePicker /></div>
        <h1>{t(isLive ? "Sign in" : "Coordinator sign in")}</h1>
        <p>{t(isLive ? "Use your coordinator or linked member account." : "Open the YuktiFlow workspace.")}</p>
        <form onSubmit={submit} className="login-form" aria-busy={busy}>
          <Field label={t("Email")} type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <Field label={t("Password")} type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
          {(error || sessionNotice) && <State kind="error">{error || sessionNotice}</State>}
          {busy && <State kind="loading">Signing in…</State>}
          <Button type="submit" disabled={busy}>{t("Sign in")} <ArrowRight size={17} aria-hidden="true" /></Button>
        </form>
        {isLive && <p className="muted"><Link className="inline-link" to="/register">{t("Register an SHG")}</Link></p>}
      </Card>
    </div>
  </main>;
}



