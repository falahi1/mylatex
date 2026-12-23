import { api, ApiError } from "../api/client";
import { events } from "../api/events";
import type { EventOf } from "../api/types";
import { useConnection } from "../stores/connection";
import { notify } from "../screens/Notices";
import { flushDrafts, needsDecision, unsavedTexts, useEditor } from "../stores/editor";
import { checkDisk } from "../stores/editorDisk";
import { message, nameOf } from "../stores/editorShared";
import { blockOf, lineHits, lineSpan, locate, trimBlock } from "./anchor";
import { useAgent } from "./store";
import { windowId } from "./window";

export { windowId };

/** Spec 6.3: the backend asks the window where a file's tab was most recently active; it learns that from these. */
export const HEARTBEAT_MS = 20_000;

type Request = { request_id: string; window_ids: string[] };
type EditRequest = EventOf<"agent.edit_request">;
type UndoRequest = EventOf<"agent.undo_request">;

/**
 * Sends the answer. False when the backend took none (409: it stopped waiting, or another tab of this window answered
 * first): what this window did for the request is then recorded nowhere, and is taken back.
 */
async function answer(r: Request, body: Record<string, unknown>): Promise<boolean> {
  try {
    await api.post(`/agent-ui/requests/${r.request_id}/answer`, { window_id: windowId(), ...body });
    return true;
  } catch (e) {
    return !(e instanceof ApiError && e.status === 409); // unreachable: the backend's own timeout says "read again"
  }
}

/** The tab of `path` in this project, whatever it shows. */
function tabOf(projectId: string, path: string) {
  const ed = useEditor.getState();
  return ed.projectId === projectId ? ed.tabs.find((t) => t.path === path) : undefined;
}

/** The tab of `path` that can take an agent's edit: open in this project and showing its own text. */
function editableTab(projectId: string, path: string) {
  const tab = tabOf(projectId, path);
  return tab?.state === "normal" ? tab : undefined;
}

/** A block of whole lines, found again by the anchoring rule (anchor.ts). */
interface Placed {
  text: string;
  occurrences: number;
  occurrence: number;
}

/** Replaces the block `placed` in the tab with `by`, when it is still there as it was. */
function replaceBlock(projectId: string, path: string, placed: Placed, by: string): boolean {
  const tab = editableTab(projectId, path);
  const at = tab ? locate(tab.text, { after_text: placed.text, occurrences: placed.occurrences, occurrence: placed.occurrence }) : null;
  if (!tab || at === null) return false;
  useEditor.getState().setText(path, tab.text.slice(0, at) + by + tab.text.slice(at + placed.text.length));
  return true;
}

/** Applies the edit to the live buffer as an ordinary unsaved edit when `old` is there exactly once (spec 6.3). */
function applyEdit(r: EditRequest): Record<string, unknown> {
  const tab = editableTab(r.project_id, r.path);
  const text = tab?.text ?? "";
  const at = text.indexOf(r.old);
  // A tab in conflict, deleted, unchecked or showing History waits for the user: the agent is told so, not to read again.
  if (!tab && tabOf(r.project_id, r.path)) return { applied: false, needs_decision: true };
  if (!tab || !r.old || at < 0 || text.indexOf(r.old, at + 1) >= 0) return { applied: false };
  const result = text.slice(0, at) + r.new + text.slice(at + r.old.length);
  const { before, after, start } = trimBlock(result, blockOf(result, at, r.old, r.new));
  const [startLine, endLine] = lineSpan(result, start, after.length);
  const hits = lineHits(result, after);
  const block = { before_text: before, after_text: after, start_line: startLine, end_line: endLine, occurrences: hits.length, occurrence: hits.indexOf(start) };
  useEditor.getState().setText(r.path, result);
  const { change_id, project_id, path, label, colour, reason } = r;
  useAgent.getState().add({ id: change_id, project_id, path, label, colour, reason, created_at: new Date().toISOString(), ...block }, true);
  return { applied: true, ...block };
}

/** An applied edit nothing records: its text goes back, unless the user has typed in it since (then it is theirs). */
function takeBackEdit(r: EditRequest, block: Record<string, unknown>) {
  const placed = { text: block.after_text as string, occurrences: block.occurrences as number, occurrence: block.occurrence as number };
  replaceBlock(r.project_id, r.path, placed, block.before_text as string);
  useAgent.getState().confirmed(r.change_id, false);
  useAgent.getState().remove(r.change_id);
}

/** An undo this window did: where the previous text now is, and the tab's whole text before and after it. */
interface Undone extends Placed {
  was: string;
  now: string;
}

/**
 * Puts the block's previous text back when it is still there as it was; a created file's clean tab closes instead.
 * Returns where the previous text now is (for taking the undo back), or null when refused.
 */
function applyUndo(r: UndoRequest): Undone | null {
  const tab = editableTab(r.project_id, r.path);
  if (!tab) return null;
  let placed: Undone = { text: "", occurrences: 0, occurrence: 0, was: tab.text, now: "" };
  if (r.create) {
    if (tab.unsaved || tab.text !== r.after_text) return null;
    useEditor.getState().close(r.path); // the backend sends the file to the Recycle Bin
  } else {
    const at = locate(tab.text, r);
    if (at === null) return null;
    const restored = tab.text.slice(0, at) + r.before_text + tab.text.slice(at + r.after_text.length);
    useEditor.getState().setText(r.path, restored);
    const hits = lineHits(restored, r.before_text);
    placed = { text: r.before_text, occurrences: hits.length, occurrence: hits.indexOf(at), was: tab.text, now: restored };
  }
  useAgent.getState().remove(r.change_id);
  return placed;
}

/** An undo nothing records: the change is still pending, so the agent's text and its mark come back. */
function takeBackUndo(r: UndoRequest, placed: Undone) {
  if (!r.create && r.before_text) replaceBlock(r.project_id, r.path, placed, r.after_text);
  // Added lines leave nothing behind to find their place by: they come back only into the text the undo left.
  else if (!r.create && editableTab(r.project_id, r.path)?.text === placed.now) useEditor.getState().setText(r.path, placed.was);
  void useAgent.getState().load(r.project_id);
}

/**
 * While a project is open in this window: tells the backend which files it has open (on every tab change, every 20 s,
 * after a reconnect), answers the agent's requests, and follows the project's pending changes. Returns the stop.
 */
export function startAgentWindow(projectId: string): () => void {
  const agent = useAgent.getState();
  void agent.load(projectId);
  let last = "";
  const announce = (force = false) => {
    const { projectId: open, tabs, active } = useEditor.getState();
    if (open !== projectId) return;
    const body = { project_id: projectId, path: active, open_paths: tabs.map((t) => t.path) };
    const key = JSON.stringify(body);
    if (key === last && !force) return;
    last = key;
    void api.post(`/agent-ui/windows/${windowId()}/active`, body).catch(() => {});
  };
  const mine = (r: Request) => r.window_ids.includes(windowId());
  const here = (e: { project_id: string }) => e.project_id === projectId;
  const offs = [
    useEditor.subscribe(() => announce()),
    useConnection.subscribe((s, prev) => {
      if (s.state !== "connected" || prev.state === "connected") return;
      announce(true); // the backend dropped this window with its socket
      void useAgent.getState().load(projectId); // events missed meanwhile
    }),
    events.subscribe("agent.edit_request", (r) => {
      if (!mine(r)) return;
      const body = applyEdit(r);
      void answer(r, body).then((taken) => !taken && body.applied && takeBackEdit(r, body));
    }),
    events.subscribe("agent.undo_request", (r) => {
      if (!mine(r)) return;
      const placed = applyUndo(r);
      void answer(r, { applied: placed !== null }).then((taken) => !taken && placed && takeBackUndo(r, placed));
    }),
    events.subscribe("agent.flush_request", (r) => {
      if (mine(r)) void flushDrafts().finally(() => answer(r, {}));
    }),
    events.subscribe("agent.unsaved_request", (r) => {
      if (mine(r)) void answer(r, { unsaved: here(r) ? unsavedTexts().map((t) => t.path) : [] });
    }),
    // The backend's records name the new paths now.
    events.subscribe("files.moved", (e) => here(e) && void useAgent.getState().load(projectId)),
    events.subscribe("agent.save_request", (r) => {
      if (!mine(r)) return;
      // Like Compile: write every modified file; a tab waiting for the user's choice stops it.
      void useEditor
        .getState()
        .saveAll()
        .then((result) => {
          if (result === "conflict") {
            // As the user's own Compile does: show the file that waits for a choice.
            const path = needsDecision();
            if (path) {
              notify({ text: `${r.label} wants to build: ${nameOf(path)} needs a decision first.` });
              void useEditor.getState().open(path);
            }
            return answer(r, { needs_decision: path ?? "an open file" });
          }
          notify({ text: `${r.label} started a build` });
          return answer(r, { saved: true });
        })
        .catch((e) => answer(r, { save_failed: message(e) }));
    }),
    events.subscribe("agent.change", (e) => {
      if (!here(e)) return;
      const store = useAgent.getState();
      store.confirmed(e.change_id);
      useAgent.setState({ connected: true, presence: { label: e.label, colour: e.colour, path: e.path, line: e.start_line, at: Date.now() } });
      if (store.changes.some((c) => c.id === e.change_id)) return;
      void store.load(projectId); // another window's, or on disk
      // On disk, the watcher skips Studio's own writes: a clean tab of the file reads it again here.
      const tab = tabOf(projectId, e.path);
      if (tab?.state === "normal" && !tab.unsaved) void checkDisk(projectId, e.path);
    }),
    events.subscribe("agent.connected", (e) => here(e) && useAgent.setState({ connected: true })),
    events.subscribe("agent.change_kept", (e) => here(e) && useAgent.getState().remove(e.change_id)),
    events.subscribe("agent.change_undone", (e) => here(e) && useAgent.getState().remove(e.change_id)),
  ];
  announce(true);
  const heartbeat = setInterval(() => announce(true), HEARTBEAT_MS);
  return () => {
    clearInterval(heartbeat);
    for (const off of offs) off();
    // Its files are no longer open here (only while the backend still has this window on this project).
    void api.del(`/agent-ui/windows/${windowId()}?project_id=${encodeURIComponent(projectId)}`).catch(() => {});
    if (useAgent.getState().projectId === projectId) useAgent.getState().leave();
  };
}
