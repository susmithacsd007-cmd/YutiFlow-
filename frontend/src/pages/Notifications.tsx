import { useLanguage } from "../components/Language";
import { useOutletContext } from "react-router-dom";
import { AlertCards } from "../components/Notifications";
import type { WorkspaceContext } from "../components/Layout";
import { PageHeading, State } from "../components/ui";

export default function Notifications() {
  const { t } = useLanguage();
  const { notifications } = useOutletContext<WorkspaceContext>();
  const { groups, loaded, error } = notifications;
  return <>
    <PageHeading title={t("Notifications")} description="Review updates that may affect orders, work or materials." />
    {error ? <State kind="error">{error}</State> : !loaded ? <State kind="loading">Loading notifications…</State> :
      <AlertCards groups={groups} />}
  </>;
}
