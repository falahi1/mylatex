import { api, ApiError } from "../api/client";
import { events } from "../api/events";
import { useConnection } from "./connection";
import { followMoves, isSaving, query, queueDraft, useEditor, type Tab, type TextFileOut } from "./editor";
import { nameOf, samePath, settled, tidy } from "./editorShared";
import { outsideChanges } from "../agent/outside";
import { useAgent } from "../agent/store";
import { notify } from "../screens/Notices";

/* Spec 15.3: a file changed on disk reloads a clean tab silently and marks an unsaved one. */

/** Your text is in a file made again at `from`, and unsaved in the tab at `to`. */
export function tellRecreated(from: string, to: string) {
  const name = nameOf(from);
  notify({ text: `${name} moved to ${to} while it was being recreated. Your text was also written to ${from}.`, persistent: true });
}

/**
 * A recreated file's tab that has moved since. Either the new file moved, or, if there still is one at the old path, the
 * original had moved before Recreate was pressed: the tab goes on as the original's, with its text unsaved. False when
 * that can't be told now.
 */
async function settleRecreated(projectId: string, t: Tab): Promise<boolean> {
  const made = t.recreated!;
  let there = true;
  try {
    await api.get(`/projects/${projectId}/file?path=${query(made.path)}`);
  } catch (e) {
    if (!(e instanceof ApiError && e.code === "not_found")) return false;
    there = false;
  }
  const now = useEditor.getState().tabs.find((x) => x.id === t.id);
  if (useEditor.getState().projectId !== projectId || now?.recreated !== made) return true; // settled meanwhile
  const change: Partial<Tab> = there ? { unsaved: true, baseHash: made.baseHash, recreated: undefined } : { recreated: undefined };
  useEditor.setState((s) => ({ tabs: s.tabs.map((x) => (x.id === t.id ? { ...x, ...change } : x)) }));
  if (there) {
    queueDraft(now.path);
    tellRecreated(made.path, now.path);
  }
  return true;
}

/**
 * Reads the file again after it changed on disk: a clean tab takes the new text; an unsaved one is marked. `moved`: the
 * app itself moved or edited files, so new text gets no marks, and a save refused for the move alone is no conflict.
 */
export async function checkDisk(projectId: string, path: string, moved = false) {
  if (isSaving(path)) return; // our own save; its answer decides
  const since = followMoves();
  const tab = useEditor.getState().tabs.find((x) => x.path === path);
  if (tab?.recreated && !samePath(tab.recreated.path, path) && !(await settleRecreated(projectId, tab))) return;
  const before = useEditor.getState().tabs.find((x) => x.path === path)?.baseHash;
  let f: TextFileOut | null;
  try {
    f = await api.get<TextFileOut>(`/projects/${projectId}/file?path=${query(path)}`);
  } catch (e) {
    if (!(e instanceof ApiError && e.code === "not_found")) return;
    f = null;
  }
  const { projectId: now, tabs } = useEditor.getState();
  const t = tabs.find((x) => x.path === path);
  if (now !== projectId || !t || t.state === "unchecked") return;
  if (t.state === "conflict" && !(moved && f?.hash === t.baseHash)) return;
  // The tab was saved or reloaded while the file was being read: what was read is older than the tab.
  if (t.baseHash !== before || isSaving(path)) return;
  const change: Partial<Tab> =
    f === null
      ? { state: "deleted" }
      : f.hash === t.baseHash
        ? { state: "normal" }
        : t.unsaved
          ? { state: "normal", diskChanged: true }
          : { state: "normal", text: f.content, baseHash: f.hash, encoding: f.encoding, eol: f.eol, diskChanged: false };
  useEditor.setState((s) => ({ tabs: s.tabs.map((x) => (x.path === path ? tidy({ ...x, ...change }) : x)) }));
  // A clean tab took another program's text: its changed lines are marked (spec 6.6). The editor has the new text by now.
  if (!moved && !since.any() && f !== null && !t.unsaved && t.state === "normal" && f.hash !== t.baseHash && f.content !== t.text) {
    useAgent.getState().setOutside(path, outsideChanges(projectId, path, t.text, f.content));
  }
}

events.subscribe("file.changed", (e) => {
  const { projectId, tabs } = useEditor.getState();
  if (e.project_id !== projectId) return;
  const t = tabs.find((x) => x.path === e.path);
  if (!t || t.state === "conflict" || t.state === "unchecked") return; // these wait for a choice or a Retry
  if (e.change === "deleted") {
    useEditor.setState((s) => ({ tabs: s.tabs.map((x) => (x.path === e.path ? tidy({ ...x, state: "deleted" }) : x)) }));
    return;
  }
  if (e.hash !== null && e.hash === t.baseHash && settled(t)) return; // our own save
  if (e.hash !== null && t.unsaved && !isSaving(e.path)) {
    // The event's hash says enough: no need to read a file whose text we won't take.
    useEditor.setState((s) => ({ tabs: s.tabs.map((x) => (x.path === e.path ? tidy({ ...x, state: "normal", diskChanged: true }) : x)) }));
    return;
  }
  void checkDisk(projectId, e.path);
});

// Changes made while the socket was down were not replayed: look at every open file again.
useConnection.subscribe((s, prev) => {
  const { projectId, tabs } = useEditor.getState();
  if (s.state !== "connected" || prev.state === "connected" || !projectId) return;
  for (const t of tabs) void checkDisk(projectId, t.path);
});
