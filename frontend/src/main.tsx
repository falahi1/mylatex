import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./theme/fonts";
import "./theme/tokens.css";
import "./theme/base.css";
import { applyAppearance } from "./theme/appearance";
import { events } from "./api/events";
import { useSettings } from "./stores/settings";
import App from "./App";

// Defaults first so the first paint is styled; the stored settings replace them once loaded.
applyAppearance({ theme: "system", uiFont: "IBM Plex Sans", uiScale: 100, codeFont: "IBM Plex Mono", codeSize: 13 });
events.connect();
void useSettings.getState().load().catch(() => {});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
