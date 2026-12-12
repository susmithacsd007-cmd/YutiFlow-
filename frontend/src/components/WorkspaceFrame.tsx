import { ArrowUp, LogOut } from "lucide-react";
import type { ReactNode } from "react";
import { Brand } from "./Layout";
import { LanguagePicker, useLanguage } from "./Language";
import { Button } from "./ui";

export default function WorkspaceFrame({navigation, name, signOut, children, mainClassName = ""}: {
  navigation?: ReactNode;
  name?: string;
  signOut: () => Promise<void>;
  children: ReactNode;
  mainClassName?: string;
}) {
  const {t} = useLanguage();
  return <div className="shell mono-shell workspace-shell">
    <a className="skip-link" href="#main-content">{t("Skip to content")}</a>
    <header className="workspace-header" id="workspace-top" tabIndex={-1}>
      <div className="workspace-bar">
        <Brand/>
        {navigation}
        <div className="workspace-account">
          {name && <span className="workspace-member-name">{name}</span>}
          <LanguagePicker/>
          <Button className="button--outline workspace-signout" aria-label="Sign out" onClick={() => void signOut()}>
            <LogOut size={16} aria-hidden="true"/><span>{t("Sign out")}</span>
          </Button>
        </div>
      </div>
    </header>
    <main id="main-content" className={`main ${mainClassName}`} tabIndex={-1}>{children}</main>
    <footer className="workspace-footer">
      <div className="workspace-bar">
        <span className="workspace-footer-name">YuktiFlow</span>
        <a className="workspace-top-link" href="#workspace-top"><ArrowUp size={15} aria-hidden="true"/>{t("Back to top")}</a>
      </div>
    </footer>
  </div>;
}
