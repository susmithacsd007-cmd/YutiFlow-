import { useEffect, useRef } from "react";
import { request } from "../api/client";
import type { GroupProfile } from "../api/workspace";
import { useLanguage } from "./Language";
import { Button, Field } from "./ui";
import WorkflowForm from "./WorkflowForm";

export default function GroupSetupDialog({profile, close, saved}: {
  profile: GroupProfile; close: () => void; saved: (profile: GroupProfile) => void;
}) {
  const { t, language } = useLanguage();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => element?.close();
  }, []);

  return <dialog ref={dialog} className="group-setup" aria-labelledby="setup-title" onCancel={close}>
    <h2 id="setup-title">{t("Set up your SHG")}</h2>
    <p>{t("Tell us about your group. You can add individual members later.")}</p>
    <WorkflowForm label="Save group details" saved={close} run={async (data) => {
      const products = String(data.get("products")).split(/[\n,]+/).map(name => name.trim()).filter(Boolean);
      if (products.length > 50 || products.some(name => name.length > 120)) {
        throw new Error("Enter up to 50 products with names of 120 characters or fewer.");
      }
      const result = await request<GroupProfile>("/workspace/profile", {
        revision: profile.revision, name: data.get("name"), organization_type: data.get("type"),
        member_count: Number(data.get("members")), language, products,
      }, undefined, "PUT");
      saved(result);
    }}>
      <Field label="SHG group name" name="name" defaultValue={profile.pending || !profile.organization_type ? "" : profile.name} maxLength={120} required/>
      <Field label="Organization type" name="type" defaultValue={profile.organization_type ?? ""} placeholder="For example, self-help group or cooperative" maxLength={120} required/>
      <Field label="Number of members" name="members" type="number" min="1" max="100000" defaultValue={profile.member_count ?? undefined} required/>
      <label className="field">{t("Products you make")}<textarea name="products" rows={3} maxLength={6000}
        placeholder={t("Mango pickle, chilli pickle, amla pickle")} defaultValue={profile.organization_type ? profile.products.join("\n") : ""}/></label>
      <p className="muted">{t("Enter one product per line or separate names with commas.")}</p>
    </WorkflowForm>
    <Button className="button--outline" onClick={close}>{profile.pending ? "Do this later" : "Close"}</Button>
  </dialog>;
}
