import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/source-sans-3/latin-400.css";
import "@fontsource/source-sans-3/latin-600.css";
import "@fontsource/atkinson-hyperlegible-next/latin-400.css";
import "@fontsource/atkinson-hyperlegible-next/latin-600.css";
import "@fontsource/inter/latin-400.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/jetbrains-mono/latin-400.css";
import "@fontsource/source-code-pro/latin-400.css";

// Spec 4.3 order. Bundled families first, then fonts installed with Windows.
export const FONT_CHOICES = {
  ui: [
    "IBM Plex Sans", "Source Sans 3", "Atkinson Hyperlegible Next", "Inter",
    "Segoe UI Variable", "Open Sans", "Roboto", "Calibri",
  ],
  code: [
    "IBM Plex Mono", "JetBrains Mono", "Source Code Pro",
    "Consolas", "Ubuntu Mono", "Lucida Console",
  ],
};

export function fontStack(name: string, kind: "ui" | "code"): string {
  const fallback = kind === "ui" ? '"IBM Plex Sans", sans-serif' : '"IBM Plex Mono", monospace';
  const safe = name.split('"').join("").split("\\").join("");
  return `"${safe}", ${fallback}`;
}
