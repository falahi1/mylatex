import { create } from "zustand";
import { useEditor } from "../stores/editor";

/** The editor asks the PDF pane (which owns the viewer) to show a source line; `n` makes a repeated request for the same line count. */
export const useShowInPdf = create<{ request: { path: string; line: number; n: number } | null }>(() => ({ request: null }));

export function requestShowInPdf(path: string, line: number): void {
  useShowInPdf.setState((s) => ({ request: { path, line, n: (s.request?.n ?? 0) + 1 } }));
}

/** Asks for the active tab's cursor line; does nothing when no file is open. */
export function requestShowCursor(): void {
  const { tabs, active } = useEditor.getState();
  const tab = tabs.find((t) => t.path === active);
  if (tab) requestShowInPdf(tab.path, tab.cursor.line);
}
