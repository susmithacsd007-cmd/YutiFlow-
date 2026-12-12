import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";
import { Check, ChevronDown, Globe2 } from "lucide-react";

import { languages, translate, type Language, type Values } from "../locales/resources";
import PickerPopover from "./PickerPopover";
export { languages, type Language };

const Context = createContext({ language: "en" as Language, setLanguage: (_language: Language) => {}, t: (text: string, values?: Values) => translate("en", text, values) });

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState<Language>(() => {
    try {
      const stored = localStorage.getItem("yuktiflow.language") ?? "en";
      return Object.hasOwn(languages, stored) ? stored as Language : "en";
    } catch { return "en"; }
  });
  useLayoutEffect(() => {
    document.documentElement.lang = language;
    try { localStorage.setItem("yuktiflow.language", language); } catch { /* Apply for this visit. */ }
  }, [language]);
  return <Context.Provider value={{ language, setLanguage, t: (text, values) => translate(language, text, values) }}>{children}</Context.Provider>;
}

export const useLanguage = () => useContext(Context);

export function LanguagePicker() {
  const { language, setLanguage, t } = useLanguage();
  return <PickerPopover label={t("Language")} className="language-picker" trigger={<>
    <Globe2 size={16} aria-hidden="true"/><span className="sr-only">{t("Language")} </span>
    <span lang={language}>{languages[language]}</span><ChevronDown className="picker-chevron" size={14} aria-hidden="true"/>
  </>}>
    {close => <>
      <p className="picker-label">{t("Language")}</p>
      {(Object.keys(languages) as Language[]).map(code => <button type="button" key={code} className="language-option" lang={code}
        aria-pressed={language === code} data-picker-focus={language === code || undefined} onClick={() => {setLanguage(code); close();}}>
        <span>{languages[code]}</span>{language === code && <Check size={16} aria-hidden="true"/>}
      </button>)}
    </>}
  </PickerPopover>;
}
