import { Moon, Sun } from "lucide-react";
import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";

export type Theme = "system" | "light" | "dark";
const key = "yuktiflow.theme";
const ThemeContext = createContext<{ preference: Theme; dark: boolean; setPreference: (theme: Theme) => void }>({
  preference: "system", dark: false, setPreference: () => {},
});

export function ThemeProvider({ children }: {children: ReactNode}) {
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const [preference, setPreference] = useState<Theme>(() => {
    try { const value = localStorage.getItem(key); return value === "light" || value === "dark" ? value : "system"; }
    catch { return "system"; }
  });
  const [systemDark, setSystemDark] = useState(media.matches);
  const dark = preference === "system" ? systemDark : preference === "dark";
  useLayoutEffect(() => {
    const query = window.matchMedia("(prefers-color-scheme: dark)");
    const change = () => setSystemDark(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    try { localStorage.setItem(key, preference); } catch { /* Theme remains active for this visit. */ }
  }, [dark, preference]);
  return <ThemeContext.Provider value={{ preference, dark, setPreference }}>{children}</ThemeContext.Provider>;
}

export const useTheme = () => useContext(ThemeContext);

export function ThemeButton() {
  const { dark, setPreference } = useTheme();
  const name = dark ? "Switch to light mode" : "Switch to dark mode";
  return <button type="button" className="icon-button" aria-label={name} title={name} onClick={() => setPreference(dark ? "light" : "dark")}>
    {dark ? <Sun size={20} aria-hidden="true" /> : <Moon size={20} aria-hidden="true" />}
  </button>;
}
