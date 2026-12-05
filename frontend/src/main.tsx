import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import "./styles.css";
import "./theme.css";
import { ThemeProvider } from "./components/Theme";

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><ThemeProvider><App /></ThemeProvider></BrowserRouter></StrictMode>,
);
