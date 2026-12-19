import { useSettings } from "../../stores/settings";

/** Shift-produced characters mapped back to their base key, so "Ctrl+Shift+." and "Ctrl+=" match on any layout we ship for. */
const BASE: Record<string, string> = { ">": ".", "+": "=", _: "-" };

function describe(e: KeyboardEvent): string {
  let key = e.key.length === 1 ? e.key.toUpperCase() : e.key;
  const mapped = BASE[e.key];
  if (mapped) key = mapped;
  const parts: string[] = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  // "+" is Shift+"=" and "_" is Shift+"-": the shift is part of the character there.
  if (e.shiftKey && !(e.key === "+" || e.key === "_")) parts.push("Shift");
  parts.push(key);
  return parts.join("+");
}

const TEXT_INPUT_TYPES = new Set(["text", "search", "url", "email", "password", "number", "tel"]);

/** A form field that takes typed text. contenteditable is left out on purpose: the editor itself is one. */
function inTextField(target: EventTarget | null): boolean {
  if (target instanceof HTMLTextAreaElement) return true;
  return target instanceof HTMLInputElement && TEXT_INPUT_TYPES.has(target.type);
}

/**
 * Binds shortcuts such as "Ctrl+B", "Ctrl+Shift+P", "F8" or "Shift+F8" on the window.
 * While a modal dialog is open they are blocked, but still kept from the browser. Returns the function that removes them.
 */
export function registerKeys(map: Record<string, () => void>): () => void {
  function onKey(e: KeyboardEvent) {
    if (e.isComposing) return;
    const combo = describe(e);
    const fn = map[combo];
    if (!fn) return;
    // Ctrl+B and Ctrl+J are left alone inside a text field (a name being typed).
    if ((combo === "Ctrl+B" || combo === "Ctrl+J") && inTextField(e.target)) return;
    // The browser must not get a bound combo (Print, Save page, Downloads) even when a dialog blocks it.
    e.preventDefault();
    if (document.querySelector('[aria-modal="true"]')) return;
    // A held Ctrl+S, Ctrl+Enter or Ctrl+Alt+J saves, compiles or shows once, not once per key repeat.
    if (e.repeat && (combo === "Ctrl+S" || combo === "Ctrl+Enter" || combo === SHORTCUTS.showInPdf)) return;
    fn();
  }
  // Capture, so the editor's own handling of Ctrl+Enter and friends does not get there first.
  window.addEventListener("keydown", onKey, true);
  return () => window.removeEventListener("keydown", onKey, true);
}

export const SCALE_MIN = 90;
export const SCALE_MAX = 150;
const SCALE_STEP = 10;

function setScale(next: number) {
  const { values, patch } = useSettings.getState();
  const current = values["ui.scale"]?.value;
  const clamped = Math.min(SCALE_MAX, Math.max(SCALE_MIN, next));
  if (clamped === current) return;
  void patch("ui.scale", clamped).catch(() => {});
}

function stepScale(delta: number) {
  const current = useSettings.getState().values["ui.scale"]?.value;
  setScale((typeof current === "number" ? current : 100) + delta);
}

/** Ctrl+= / Ctrl+- / Ctrl+0: interface size (spec 4.3). Register once for the whole window. */
export function scaleKeys(): Record<string, () => void> {
  return {
    "Ctrl+=": () => stepScale(SCALE_STEP),
    "Ctrl+-": () => stepScale(-SCALE_STEP),
    "Ctrl+0": () => setScale(100),
  };
}

/** The one list of shortcut labels (spec 13), so tooltips, the palette and the bindings agree. */
export const SHORTCUTS = {
  compile: "Ctrl+Enter",
  stop: "Ctrl+Shift+.",
  save: "Ctrl+S",
  toggleFiles: "Ctrl+B",
  toggleBottom: "Ctrl+J",
  nextProblem: "F8",
  previousProblem: "Shift+F8",
  quickOpen: "Ctrl+P",
  palette: "Ctrl+Shift+P",
  showInPdf: "Ctrl+Alt+J",
} as const;
