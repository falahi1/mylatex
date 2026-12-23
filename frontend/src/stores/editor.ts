import { create, type StoreApi } from "zustand";
import { api, ApiError } from "../api/client";
import { useAgent } from "../agent/store";
import { createDraftSender, type DraftSender } from "../drafts/sender";
import { historyActions, type HistoryVersion } from "./editorHistory";
import { recoveryActions } from "./editorRecovery";
import { saveActions } from "./editorSave";
import { bodyOf, dropDraft, keptOf, movedPath, nameOf, query, samePath, settled, tidy, why } from "./editorShared";
import "./editorDisk"; // file.changed and reconnect: keeps open tabs in step with the disk
import "./editorMoves"; // files.moved: open and kept tabs follow

export { query };

export type Eol = "lf" | "crlf";

/** A build problem placed on a line of an open file (spec 6.4). */
export interface Marker {
  line: number;
  severity: "error" | "warning" | "info";
  message: string;
}

export interface Tab {
  /** Stays the same while its path changes; closed with unsaved edits and opened again, it is the same tab. */
  id: number;
  /** The canonical project-relative path the API returned. */
  path: string;
  /** LF only, whatever the file uses on disk. */
  text: string;
  baseHash: string | null;
  encoding: string;
  eol: Eol;
  unsaved: boolean;
  /** The file changed on disk while this tab had unsaved edits; Ctrl+S will meet the conflict. */
  diskChanged: boolean;
  /**
   * "conflict" and "deleted" wait for a choice in their views (spec 9). "unchecked": the stored drafts couldn't be read,
   * so editing waits; a draft sent now could overwrite the crash-recovery copy. "history": an old version is shown read-only (`history`).
   */
  state: "normal" | "conflict" | "deleted" | "unchecked" | "history";
  /** The old version shown while `state` is "history". */
  history?: HistoryVersion;
  cursor: { line: number; column: number };
  scrollTop: number;
  /** When the stored draft this tab came back from was written; the conflict and deleted views say so. */
  draftAt?: string | null;
  /**
   * Set by Recreate: where the file was made again, and the hash the tab was based on before. If the file had not been
   * deleted but moved, its text is not what this window wrote (see checkDisk).
   */
  recreated?: { path: string; baseHash: string | null };
}

export interface TextFileOut {
  path: string;
  content: string;
  hash: string;
  encoding: string;
  eol: Eol;
}

/** backend DraftOut (GET /projects/{id}/drafts) */
export interface DraftOut {
  path: string;
  content: string;
  base_hash: string | null;
  saved_at?: string;
}

export type SaveResult = "saved" | "conflict";

export interface EditorStore {
  projectId: string | null;
  tabs: Tab[];
  /** Closed tabs whose unsaved edits are kept (they count as unsaved, and Compile saves them). */
  closedUnsaved: string[];
  active: string | null;
  /** Problems per path from the latest build (Task 11 fills it). */
  markers: Record<string, Marker[]>;
  /** A request to put the cursor on a line of an open file; the editor takes it and clears it. */
  jump: { path: string; line: number; flash?: boolean } | null;
  drafts: { diskFull: boolean; lastStoredAt: number | null };
  /** The last open or save failure, shown under the tabs until dismissed. */
  error: string | null;
  enter: (projectId: string) => void;
  /** Sends pending drafts and closes every tab (project switch or the project list). */
  leave: () => void;
  open: (path: string) => Promise<void>;
  activate: (path: string) => void;
  /** Opens the file if needed, shows it and moves the cursor to `line` (1-based); `flash` marks the line for a second. */
  goTo: (path: string, line: number, opts?: { flash?: boolean }) => Promise<void>;
  clearJump: () => void;
  close: (path: string) => void;
  setText: (path: string, text: string) => void;
  setView: (path: string, view: { cursor?: Tab["cursor"]; scrollTop?: number }) => void;
  save: (path: string) => Promise<SaveResult>;
  saveAll: () => Promise<SaveResult>;
  dismissError: () => void;
  /** Reads a file into a tab: from the kept copy of a closed unsaved tab, else from disk and the stored drafts. */
  loadTab: (projectId: string, path: string) => Promise<Tab>;
  /** Retry for an "unchecked" tab: reads the drafts again. */
  recheck: (path: string) => Promise<void>;
  /** Adds the tabs a restore built (unless the project changed meanwhile) and shows `active`. */
  restoreTabs: (projectId: string, tabs: Tab[], active: string | null) => void;
  /** Conflict view: your text on top of the file now on disk, as unsaved edits. */
  keepMine: (path: string, diskHash: string) => void;
  /** Conflict view: the draft goes and the file's text comes in. */
  takeFile: (path: string) => Promise<void>;
  /** Writes the tab's text to a new file at `newPath`; refused (409) if that file exists. */
  saveCopy: (path: string, newPath: string) => Promise<void>;
  /** Deleted view: writes the text back to its path as a new file. */
  recreate: (path: string) => Promise<SaveResult>;
  /** Deleted view: deletes the stored draft and closes the tab. */
  discardDraft: (path: string) => Promise<void>;
  markDeleted: (path: string) => void;
  /** History tab: shows version `entryId` of the file read-only in its tab. */
  viewVersion: (path: string, entryId: string) => Promise<void>;
  /** History view: back to the current text. */
  leaveHistory: (path: string) => void;
  /** History view: writes the shown version over the file (see editorHistory). */
  restoreVersion: (path: string) => Promise<SaveResult>;
  /**
   * A file or folder went from `from` to `to`: the tabs of it and below it (open or kept, unsaved text and draft included)
   * follow; their markers go. Doing it again changes nothing.
   */
  retarget: (from: string, to: string) => void;
}

/** The moves made since some moment, for work that began with a path and goes on after a wait. */
export interface Moves {
  /** Where the file that was at `path` at that moment is now. */
  now: (path: string) => string;
  /** Whether anything moved: what was read of any file before may be out of date. */
  any: () => boolean;
}

/** What the save and recovery actions share with the store. */
export interface EditorCtx {
  get: () => EditorStore;
  set: StoreApi<EditorStore>["setState"];
  tabOf: (path: string) => Tab | undefined;
  /** Where a tab, open or kept, is now: another tab may have come to the path it had. */
  pathOf: (id: number) => string | undefined;
  patch: (path: string, change: Partial<Tab> | ((t: Tab) => Partial<Tab>)) => void;
  sender: () => DraftSender | null;
  closed: () => Map<string, Tab>;
  /** The draft of `path` was dropped for a write that did not happen: queue it again (from the kept copy if the tab closed). */
  requeue: (path: string) => void;
  /** Waits until no save holds any of `paths`, then holds them all: one save per path at a time. Files that move stay held. */
  hold: (paths: string[]) => Promise<() => void>;
}

/** Above this, a draft can't go with `keepalive` (the browser's 64 KB limit). */
const KEEPALIVE_MAX_CHARS = 60_000;

let sender: DraftSender | null = null;
/** This project's tabs as they were when closed (or left): an unsaved one reopens from here, and its drafts carry its hash. */
let closed: Map<string, Tab> = new Map();
/** Saves in flight per path; a draft for the path waits for its save, so it carries the new base hash. */
const saving = new Map<string, Promise<void>>();
const opening = new Map<string, Promise<void>>();
/** The moves in this project since the window entered it, oldest first. */
let moves: { from: string; to: string }[] = [];

/** Follows the moves from now on. */
export function followMoves(): Moves {
  const log = moves;
  const seen = log.length;
  return {
    now: (path) => log.slice(seen).reduce((p, m) => movedPath(p, m.from, m.to) ?? p, path),
    any: () => log.length > seen,
  };
}

/** A save of `path` is in flight: its answer, not a file event, decides the tab's state. */
export const isSaving = (path: string) => saving.has(path);

/** Resolves when no save of `path` is in flight or waiting. */
export async function whenSaved(path: string) {
  while (saving.has(path)) await saving.get(path);
}

export const useEditor = create<EditorStore>((set, get) => {
  const tabOf = (path: string) => get().tabs.find((t) => t.path === path);
  const pathOf = (id: number) => [...get().tabs, ...closed.values()].find((t) => t.id === id)?.path;
  const patch: EditorCtx["patch"] = (path, change) =>
    set((s) => ({ tabs: s.tabs.map((t) => (t.path === path ? tidy({ ...t, ...(typeof change === "function" ? change(t) : change) }) : t)) }));

  function makeSender(projectId: string, kept: Map<string, Tab>): DraftSender {
    return createDraftSender({
      put: async (path, text, keepalive) => {
        await saving.get(path);
        const st = get();
        const t = (st.projectId === projectId ? st.tabs.find((x) => x.path === path) : undefined) ?? kept.get(path);
        if (!t?.unsaved) return; // moved away, or saved while the draft waited
        await api.put(`/projects/${projectId}/draft`, bodyOf(t, text), { keepalive: keepalive && text.length < KEEPALIVE_MAX_CHARS });
      },
      onSent: (_path, at) => set({ drafts: { diskFull: false, lastStoredAt: at } }),
      onFailed: (_path, e) => {
        if (e instanceof ApiError && e.code === "disk_full") set((st) => ({ drafts: { ...st.drafts, diskFull: true } }));
      },
    });
  }

  function requeue(path: string) {
    const t = tabOf(path) ?? closed.get(path);
    if (t?.unsaved) sender?.edited(path, t.text);
  }

  const hold: EditorCtx["hold"] = async (paths) => {
    const { now } = followMoves();
    while (paths.some((p) => saving.has(now(p)))) await Promise.all(paths.map((p) => saving.get(now(p))));
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    for (const p of paths) saving.set(now(p), gate);
    return () => {
      for (const [p, g] of [...saving]) if (g === gate) saving.delete(p);
      release();
    };
  };

  /** The draft of an unsaved tab that moved: sent for the new path, and none is left at the old one. */
  function moveDraft(projectId: string, from: string, to: string, text: string) {
    const s = sender;
    if (!s) return;
    const answered = s.discard(from);
    s.edited(to, text);
    void answered.then(() => {
      s.flush(to);
      // A request for the old path may have reached the backend after the move. In another case the name has the same draft.
      const again = get().projectId === projectId && (tabOf(from) ?? closed.get(from))?.unsaved;
      if (!samePath(from, to) && !again) void dropDraft(projectId, from);
    });
  }

  /** Reads a file into a tab, again if files moved meanwhile: its path, its lines or its draft may have changed. */
  async function loadMoving(projectId: string, path: string): Promise<Tab> {
    const since = followMoves();
    try {
      const tab = await get().loadTab(projectId, path);
      if (!since.any()) return tab;
    } catch (e) {
      if (!since.any()) throw e;
    }
    return loadMoving(projectId, since.now(path));
  }

  /** The kept copies of a project; their unsaved paths are mirrored in the store's `closedUnsaved`. */
  function keptTabs(): Map<string, Tab> {
    const sync = () => {
      if (map !== closed || get().projectId === null) return;
      set({ closedUnsaved: [...map.values()].filter((t) => t.unsaved).map((t) => t.path) });
    };
    const map = new (class extends Map<string, Tab> {
      override set(path: string, tab: Tab) {
        super.set(path, tab);
        sync();
        return this;
      }
      override delete(path: string) {
        const had = super.delete(path);
        if (had) sync();
        return had;
      }
    })();
    return map;
  }

  const ctx: EditorCtx = { get, set, tabOf, pathOf, patch, sender: () => sender, closed: () => closed, requeue, hold };

  return {
    projectId: null,
    tabs: [],
    closedUnsaved: [],
    active: null,
    markers: {},
    jump: null,
    drafts: { diskFull: false, lastStoredAt: null },
    error: null,

    enter: (projectId) => {
      if (get().projectId === projectId) return;
      get().leave();
      closed = keptTabs();
      moves = [];
      sender = makeSender(projectId, closed);
      set({ projectId, closedUnsaved: [] });
    },

    leave: () => {
      for (const t of get().tabs) closed.set(t.path, keptOf(t));
      sender?.flush();
      sender?.dispose();
      sender = null;
      set({ projectId: null, tabs: [], closedUnsaved: [], active: null, markers: {}, jump: null, error: null });
    },

    open: async (path) => {
      const projectId = get().projectId;
      if (!projectId) return;
      if (tabOf(path)) return get().activate(path);
      let job = opening.get(path);
      if (!job) {
        job = (async () => {
          try {
            const tab = await loadMoving(projectId, path);
            if (get().projectId !== projectId) return;
            if (!tabOf(tab.path)) {
              closed.delete(tab.path);
              set((s) => ({ tabs: [...s.tabs, tab] }));
            }
            get().activate(tab.path);
          } catch (e) {
            const reason = e instanceof ApiError && e.code === "not_text" ? "it isn't a text file" : why(e);
            set({ error: `Couldn't open ${nameOf(path)}: ${reason}.` });
          }
        })().finally(() => opening.delete(path));
        opening.set(path, job);
      }
      await job;
    },

    activate: (path) => {
      const prev = get().active;
      if (prev === path || !tabOf(path)) return;
      if (prev) sender?.flush(prev); // spec 9: a tab switch sends the draft at once
      set({ active: path });
    },

    goTo: async (path, line, opts) => {
      const { now } = followMoves();
      await get().open(path);
      const at = now(path);
      if (tabOf(at)) set({ jump: opts?.flash ? { path: at, line, flash: true } : { path: at, line } });
    },

    clearJump: () => set({ jump: null }),

    close: (path) => {
      const { tabs, active } = get();
      const at = tabs.findIndex((t) => t.path === path);
      if (at < 0) return;
      const tab = tabs[at];
      if (tab.unsaved) closed.set(path, keptOf(tab));
      else closed.delete(path);
      sender?.flush(path); // an unsaved tab keeps its draft, and reopens from the kept copy
      const rest = tabs.filter((t) => t.path !== path);
      const next = active === path ? (rest[at - 1] ?? rest[at] ?? null)?.path ?? null : active;
      set((s) => {
        const markers = { ...s.markers };
        delete markers[path];
        return { tabs: rest, active: next, markers };
      });
    },

    setText: (path, text) => {
      const t = tabOf(path);
      // A conflict or an unchecked tab takes no edits: its choice (or Retry) comes first.
      if (!t || t.text === text || t.state === "conflict" || t.state === "unchecked") return;
      patch(path, { text, unsaved: true });
      sender?.edited(path, text);
    },

    setView: (path, view) => patch(path, view),

    retarget: (from, to) => {
      const { projectId, tabs, active } = get();
      if (!projectId) return;
      moves.push({ from, to });
      const moved = (p: string) => movedPath(p, from, to);
      /** The new path, for a file that was replaced under another spelling of it: Windows takes both for one file. */
      const respelled = (p: string) => (moved(p) === null && p !== to && samePath(p, to) ? to : null);
      for (const [p, gate] of [...saving]) {
        const n = moved(p) ?? respelled(p);
        if (n === null) continue;
        saving.delete(p);
        saving.set(n, gate);
      }
      // Unsaved text at a new path (typed at the last moment in a file that was replaced) stays there. A clean tab that
      // should go there closes; an unsaved one keeps its old path, as a deleted file's, so that neither text is lost.
      const held = [...tabs, ...closed.values()].filter((t) => t.unsaved && moved(t.path) === null);
      const taken = (path: string) => held.some((t) => samePath(t.path, path));
      const follow = (t: Tab, path: string): Tab => ({
        ...t,
        path,
        state: t.state === "deleted" ? "normal" : t.state,
        // Being recreated at the old path at this moment: at the new one it is the file it was before.
        ...(t.recreated && t.baseHash === null ? { baseHash: t.recreated.baseHash, recreated: undefined } : {}),
      });
      const arrived: string[] = [];
      const replaced = (path: string) => arrived.some((p) => samePath(p, path));
      const drafts: [from: string, to: string, text: string][] = [];
      const stayed: string[] = [];
      for (const [p, t] of [...closed]) {
        const n = moved(p);
        if (n === null) continue;
        if (taken(n) && t.unsaved) {
          closed.set(p, { ...t, state: "deleted" });
          stayed.push(p);
          continue;
        }
        closed.delete(p);
        if (taken(n)) continue;
        closed.set(n, follow(t, n));
        if (!t.unsaved) continue;
        arrived.push(n);
        drafts.push([p, n, t.text]);
      }
      for (const [p, t] of [...closed]) {
        const n = respelled(p);
        if (n === null) continue;
        closed.delete(p);
        if (!t.unsaved) continue;
        closed.set(n, { ...t, path: n });
        drafts.push([p, n, t.text]);
      }
      const next = tabs.flatMap((t): Tab[] => {
        const n = moved(t.path);
        if (n === null) return [t];
        if (taken(n)) {
          if (!t.unsaved) return [];
          stayed.push(t.path);
          return [{ ...t, state: "deleted" }];
        }
        arrived.push(n);
        if (t.unsaved) drafts.push([t.path, n, t.text]);
        return [follow(t, n)];
      });
      // A clean tab of a file that was replaced gives way to the tab that comes to its path.
      const gone = new Set(tabs.filter((t) => replaced(t.path)));
      const left = next
        .filter((t) => !gone.has(t))
        .map((t) => {
          const n = respelled(t.path);
          if (n === null) return t;
          if (t.unsaved) drafts.push([t.path, n, t.text]);
          return { ...t, path: n };
        });
      // Before the tabs: the editor drops the marks of files that aren't open.
      useAgent.getState().retargetOutside(from, to);
      set((s) => {
        const markers = { ...s.markers };
        for (const p of Object.keys(markers)) if (moved(p) !== null || respelled(p) !== null || replaced(p)) delete markers[p];
        const choices = active === null ? [] : [active, moved(active), respelled(active), left[0]?.path];
        const jumpTo = s.jump && (moved(s.jump.path) ?? respelled(s.jump.path));
        return {
          tabs: left,
          markers,
          active: choices.find((p) => left.some((t) => t.path === p)) ?? null,
          jump: s.jump && jumpTo ? { ...s.jump, path: jumpTo } : s.jump,
        };
      });
      for (const [p, n, text] of drafts) moveDraft(projectId, p, n, text);
      stayed.forEach(requeue);
    },

    ...saveActions(ctx),
    ...recoveryActions(ctx),
    ...historyActions(ctx),

    dismissError: () => set({ error: null }),
  };
});

/** The commands the editor screen's keys and menus call. */
export function saveActive() {
  const { active, save } = useEditor.getState();
  if (active) void save(active).catch(() => {});
}

/** Queues the unsaved text of an open tab as its draft. */
export function queueDraft(path: string) {
  const t = useEditor.getState().tabs.find((x) => x.path === path);
  if (t?.unsaved) sender?.edited(path, t.text);
}

/** Sends every pending draft and waits for it; false when some text is still unsent or in flight. */
export function flushDrafts(): Promise<boolean> {
  return sender ? sender.flushAll() : Promise.resolve(true);
}

export function saveAllTabs() {
  void useEditor.getState().saveAll().catch(() => {});
}

export function openFile(path: string) {
  void useEditor.getState().open(path);
}

/** The first unsaved file, open or closed, that waits for a choice in its view (conflict, deleted, unchecked); saveAll stops at it. */
export function needsDecision(): string | null {
  const open = useEditor.getState().tabs;
  const kept = [...closed.values()].filter((t) => !open.some((o) => o.path === t.path));
  return [...open, ...kept].find((t) => t.unsaved && !settled(t))?.path ?? null;
}

/** Every unsaved text in this window: open tabs, then closed tabs whose edits are kept (the down bar's rescue copy). */
export function unsavedTexts(): { path: string; text: string }[] {
  const open = useEditor.getState().tabs.filter((t) => t.unsaved);
  const kept = [...closed.values()].filter((t) => t.unsaved && !open.some((o) => o.path === t.path));
  return [...open, ...kept].map((t) => ({ path: t.path, text: t.text }));
}
