import { LanguagePicker, useLanguage } from "../components/Language";
import { Card, PageHeading } from "../components/ui";
import { useTheme, type Theme } from "../components/Theme";

const choices: { value: Theme; label: string }[] = [
  { value: "system", label: "Match this device" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" },
];

export default function Settings() {
  const { t } = useLanguage();
  const { preference, setPreference } = useTheme();
  return <>
    <PageHeading title={t("Settings")} description="Set how YuktiFlow appears on this device." />
    <Card><LanguagePicker /></Card>
    <Card><h2>{t("Appearance")}</h2>
      <fieldset className="appearance-options" aria-label="Colour theme">
        {choices.map(({ value, label }) => <label key={value} className="check-field">
          <input name="theme" type="radio" checked={preference === value} onChange={() => setPreference(value)} />{t(label)}
        </label>)}
      </fieldset>
    </Card>
  </>;
}
