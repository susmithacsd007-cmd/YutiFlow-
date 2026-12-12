import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { LanguageProvider } from "./components/Language";
import "./styles.css";
import "./theme.css";
import "./monochrome.css";
import "./workspace.css";
import { ThemeProvider } from "./components/Theme";

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><ThemeProvider><LanguageProvider><App /></LanguageProvider></ThemeProvider></BrowserRouter></StrictMode>,
);
