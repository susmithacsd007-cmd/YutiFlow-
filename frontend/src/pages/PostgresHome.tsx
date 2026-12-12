import { Link, useOutletContext } from "react-router-dom";
import { Package, UsersRound } from "lucide-react";
import { useLanguage } from "../components/Language";
import { Button, Card, PageHeading, State } from "../components/ui";
import type { GroupProfile } from "../api/workspace";

export type WorkspaceContext = {profile?: GroupProfile; profileError: string; openSetup: () => void; reloadProfile: () => void};

export default function PostgresHome() {
  const { t } = useLanguage();
  const { profile, profileError, openSetup, reloadProfile } = useOutletContext<WorkspaceContext>();
  return <div className="workspace-home">
    <PageHeading title="Home"/>
    {profileError && <State kind="error"><p>{t(profileError)}</p><Button onClick={reloadProfile}>Try again</Button></State>}
    {profile && <Card>
      <div className="workspace-card-title">
        <div><h2>{profile.organization_type ? profile.name : t("Set up your SHG")}</h2>
          {profile.organization_type && <p>{profile.organization_type} · {t("{count} members", {count: profile.member_count ?? 0})}</p>}
        </div>
        <Button className="button--outline" onClick={openSetup}>{profile.organization_type ? "Edit group details" : "Set up your SHG"}</Button>
      </div>
      {profile.organization_type && profile.products.length > 0 && <><h3>{t("Products you make")}</h3><ul className="product-list">{profile.products.map(name => <li key={name}>{name}</li>)}</ul></>}
    </Card>}
    <div className="workspace-actions">
      <Link to="/inventory" className="card workspace-link"><Package aria-hidden="true"/><div><h2>{t("Inventory")}</h2><p>{t("Add stock or see what you have on hand.")}</p></div></Link>
      <Link to="/members" className="card workspace-link"><UsersRound aria-hidden="true"/><div><h2>{t("Members")}</h2><p>{t("Add the people in your group when you are ready.")}</p></div></Link>
    </div>
  </div>;
}
