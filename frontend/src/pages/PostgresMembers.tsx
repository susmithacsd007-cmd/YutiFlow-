import { useEffect, useState } from "react";
import { request } from "../api/client";
import { languages, useLanguage } from "../components/Language";
import { Card, Field, PageHeading, State } from "../components/ui";
import WorkflowForm from "../components/WorkflowForm";

type Member = {id: number; name: string; workMode: string | null; preferredLanguage: keyof typeof languages | null};

export default function PostgresMembers() {
  const {t} = useLanguage();
  const [members, setMembers] = useState<Member[]>();
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    request<Member[]>("/members").then(value => { if (active) setMembers(value); })
      .catch((failure: Error) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [version]);
  return <div className="workspace-home">
    <PageHeading title="Members"/>
    <Card><h2>{t("Add member")}</h2>
      <WorkflowForm key={version} label="Save member" saved={() => setVersion(n => n + 1)} run={data => request("/members", {
        name: data.get("name"), phone: data.get("phone") || null, work_mode: data.get("work_mode"),
        preferred_language: data.get("preferred_language") || null,
      })}>
        <div className="form-grid">
          <Field name="name" label="Member name" required maxLength={120}/>
          <Field name="phone" label="Phone (optional)" type="tel" maxLength={40}/>
          <label className="field">{t("Work location")}<select name="work_mode" defaultValue="" required>
            <option value="" disabled>{t("Choose a work location")}</option><option value="home">{t("At home")}</option>
            <option value="centre">{t("At the group centre")}</option><option value="hybrid">{t("Both")}</option>
          </select></label>
          <label className="field">{t("Preferred language")}<select name="preferred_language" defaultValue="">
            <option value="">{t("Choose a language")}</option>
            {Object.entries(languages).map(([code, name]) => <option value={code} key={code} lang={code}>{name}</option>)}
          </select></label>
        </div>
      </WorkflowForm>
    </Card>
    {error && <State kind="error">{error}</State>}
    {members && <Card><h2>{t("Group members")}</h2>{members.length ? <ul className="split-list">{members.map(member =>
      <li key={member.id}>{member.name}{member.preferredLanguage && ` · ${languages[member.preferredLanguage] ?? member.preferredLanguage}`}</li>)}</ul>
      : <p>{t("No members added yet.")}</p>}</Card>}
  </div>;
}
