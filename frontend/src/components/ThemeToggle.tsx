import { Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { useSettings } from "../stores/settings";
import { Button } from "./Button";

const QUERY = "(prefers-color-scheme: dark)";

function subscribeSystem(onChange: () => void): () => void {
  const mql = window.matchMedia(QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

const systemIsDark = () => window.matchMedia(QUERY).matches;

export function ThemeToggle() {
  const setting = useSettings((s) => s.values["editor.theme"]?.value);
  const patch = useSettings((s) => s.patch);
  // The theme on screen: the setting, or the system preference (followed live) when it is "system".
  const system = useSyncExternalStore(subscribeSystem, systemIsDark);
  const dark = setting === "dark" || (setting !== "light" && system);
  const label = dark ? "Switch to light theme" : "Switch to dark theme";
  const Icon = dark ? Sun : Moon;
  return (
    <Button variant="ghost" aria-label={label} title={label} onClick={() => void patch("editor.theme", dark ? "light" : "dark").catch(() => {})}>
      <Icon size={14} aria-hidden="true" />
    </Button>
  );
}
