import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { workspaceApi, type GroupProfile } from "../api/workspace";
import type { WorkspaceContext } from "../pages/PostgresHome";
import { useLanguage } from "./Language";
import GroupSetupDialog from "./GroupSetupDialog";
import WorkspaceFrame from "./WorkspaceFrame";

export default function PostgresLayout({signOut}: {signOut: () => Promise<void>}) {
  const {t} = useLanguage();
  const [profile, setProfile] = useState<GroupProfile>();
  const [profileError, setProfileError] = useState("");
  const [setupOpen, setSetupOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setProfileError("");
    workspaceApi.profile().then(group => {
      if (!active) return;
      setProfile(group);
      if (group.pending) setSetupOpen(true);
    }).catch((failure: Error) => { if (active) setProfileError(failure.message); });
    return () => { active = false; };
  }, [revision]);
  const context: WorkspaceContext = {profile, profileError, openSetup: () => setSetupOpen(true), reloadProfile: () => setRevision(n => n + 1)};
  return <WorkspaceFrame signOut={signOut} navigation={<nav className="workspace-navigation workspace-navigation--postgres" aria-label={t("Main navigation")}>
      <NavLink to="/" end>{t("Home")}</NavLink><NavLink to="/orders">{t("Orders")}</NavLink><NavLink to="/inventory">{t("Inventory")}</NavLink><NavLink to="/earnings">{t("Earnings")}</NavLink><NavLink to="/yukti-ai">Yukti AI</NavLink>
    </nav>}>
    <Outlet context={context}/>
    {setupOpen && profile && <GroupSetupDialog profile={profile} close={() => setSetupOpen(false)} saved={setProfile}/>}
  </WorkspaceFrame>;
}
