import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";

import { languages, translate, type Language, type Values } from "../locales/resources";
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
  return <label className="language-picker"><span>{t("Language")}</span>
    <select value={language} onChange={event => setLanguage(event.target.value as Language)}>
      {Object.entries(languages).map(([code, name]) => <option key={code} value={code} lang={code}>{name}</option>)}
    </select>
  </label>;
}
