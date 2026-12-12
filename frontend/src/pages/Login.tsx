import { LanguagePicker, useLanguage } from "../components/Language";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { auth } from "../api/auth";
import { isLive, isPostgres } from "../api/client";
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

  return <main className="login login-compact">
    <div className="login-wrap">
      <Card className="login-card">
        <div className="login-bar"><Brand/><LanguagePicker /></div>
        <h1>{t(isLive ? "Sign in" : "Coordinator sign in")}</h1>
        {!isLive && <p>{t("Open the YuktiFlow workspace.")}</p>}
        <form onSubmit={submit} className="login-form" aria-busy={busy}>
          <Field label={t("Email")} type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <Field label={t("Password")} type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
          {(error || sessionNotice) && <State kind="error">{error || sessionNotice}</State>}
          {busy && <State kind="loading">Signing in…</State>}
          <Button type="submit" disabled={busy}>{t("Sign in")} <ArrowRight size={17} aria-hidden="true" /></Button>
        </form>
        {isLive && <p className="muted"><Link className="inline-link" to="/register">{t(isPostgres ? "Create an account" : "Register an SHG")}</Link></p>}
      </Card>
    </div>
  </main>;
}



