import { fontStack } from "./fonts";

export interface Appearance {
  theme: "system" | "light" | "dark";
  uiFont: string;
  uiScale: number; // percent
  codeFont: string;
  codeSize: number; // px
}

let stopWatching: (() => void) | null = null;

export function applyAppearance(a: Appearance, root: HTMLElement = document.documentElement): void {
  stopWatching?.();
  stopWatching = null;

  root.style.setProperty("--font-ui", fontStack(a.uiFont, "ui"));
  root.style.setProperty("--font-code", fontStack(a.codeFont, "code"));
  root.style.setProperty("--code-size", `${a.codeSize}px`);
  root.style.setProperty("zoom", String(a.uiScale / 100));

  if (a.theme === "system") {
    const mql = window.matchMedia("(prefers-color-scheme: dark)");
    const sync = (e: { matches: boolean }) => root.classList.toggle("dark", e.matches);
    sync(mql);
    mql.addEventListener("change", sync);
    stopWatching = () => mql.removeEventListener("change", sync);
  } else {
    root.classList.toggle("dark", a.theme === "dark");
  }
}
