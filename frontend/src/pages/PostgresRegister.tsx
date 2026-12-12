import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { auth } from "../api/auth";
import { request } from "../api/client";
import { LanguagePicker, useLanguage } from "../components/Language";
import { Brand } from "../components/Layout";
import { Button, Card, Field, State } from "../components/ui";
import type { Coordinator } from "../types/auth";

export default function PostgresRegister({onSignIn}: {onSignIn: (account: Coordinator) => void}) {
  const {t, language} = useLanguage();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function register(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const credentials = {email: String(fields.get("email")), password: String(fields.get("password"))};
    setBusy(true);
    setError("");
    try {
      await request("/auth/register", {name: fields.get("name"), language, ...credentials});
      onSignIn(await auth.signIn(credentials));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not create your account.");
    } finally {
      setBusy(false);
    }
  }

  return <main className="login login-compact"><div className="login-wrap"><Card className="login-card">
    <div className="login-bar"><Brand/><LanguagePicker/></div>
    <h1>{t("Create an account")}</h1>
    <form className="login-form" onSubmit={register}>
      <Field label="Your name" name="name" autoComplete="name" maxLength={120} required/>
      <Field label="Email" name="email" type="email" autoComplete="email" maxLength={254} required/>
      <Field label="Password" name="password" type="password" autoComplete="new-password" minLength={10} maxLength={128} hint="Use at least 10 characters." required/>
      {error && <State kind="error">{error}</State>}
      <Button type="submit" disabled={busy}>{busy ? "Creating account…" : "Create an account"}</Button>
    </form>
    <Link to="/login" className="inline-link">{t("Sign in")}</Link>
  </Card></div></main>;
}
