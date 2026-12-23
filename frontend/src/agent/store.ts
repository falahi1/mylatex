import { create } from "zustand";
import { api } from "../api/client";
import { notify } from "../screens/Notices";
import { message, movedPath } from "../stores/editorShared";
import { isOutside } from "./outside";

/** backend/studio/agent/changes.py Change (GET /agent-ui/{project_id}/changes): a pending agent change. */
export interface AgentChange {
  id: string;
  project_id: string;
  path: string;
  label: string;
  /** A colour token: agent-claude, agent-codex, agent-gemini or agent-other. */
  colour: string;
  reason: string;
  created_at: string;
  before_text: string;
  after_text: string;
  start_line: number;
  end_line: number;
  occurrences: number;
  occurrence: number;
  /** The agent created the file. */
  created?: boolean;
}

/** The latest agent activity in this project, for the tab bar's label. */
export interface Presence {
  label: string;
  colour: string;
  path: string;
  line: number;
  at: number;
}

interface AgentStore {
  projectId: string | null;
  /** This project's pending changes, oldest first. */
  changes: AgentChange[];
  presence: Presence | null;
  /** Changes other programs made to files open in a clean tab: marked in this window only, never in the Changes tab (spec 6.6). */
  outside: AgentChange[];
  /** An agent has connected to this project in this run, or had changes waiting on entering it (the Changes tab shows). */
  connected: boolean;
  /** Reads the project's pending changes (on entering it, and when another window or the disk got one). */
  load: (projectId: string) => Promise<void>;
  leave: () => void;
  /** `local`: this window applied it, and the backend's record of it may not exist yet. */
  add: (change: AgentChange, local?: boolean) => void;
  /**
   * The backend has recorded a change this window applied (its agent.change event came), or, with `recorded` false,
   * nothing will record it (this window took it back).
   */
  confirmed: (id: string, recorded?: boolean) => void;
  /** A new change by another program replaces the file's earlier marks of such changes (Undo then only reaches the newest). */
  setOutside: (path: string, changes: AgentChange[]) => void;
  /** A file or folder went from `from` to `to`: the marks in it follow (the pending ones are also read again, see requests.ts). */
  retargetOutside: (from: string, to: string) => void;
  /** Drops the outside marks of files that are no longer open. */
  pruneOutside: (isOpen: (path: string) => boolean) => void;
  remove: (id: string) => void;
  /** Resolves true when the change is resolved (or its Keep is queued), false when the backend refused it (it stays pending). */
  keep: (id: string) => Promise<boolean>;
  undo: (id: string) => Promise<boolean>;
  keepAll: () => Promise<void>;
  /** Puts back every change whose text is still as the agent left it; says how many it couldn't. */
  undoAll: () => Promise<void>;
}

const AGENT_COLOURS = new Set(["agent-claude", "agent-codex", "agent-gemini", "agent-other"]);
/** The CSS colour of an agent's token; an unknown token draws as agent-other. */
export const colourOf = (token: string) => `var(--${AGENT_COLOURS.has(token) ? token : "agent-other"})`;

/** Ids of changes this window applied whose agent.change event hasn't come yet. */
const unconfirmed = new Set<string>();
/** Keeps asked for (by typing in the block) before the backend had recorded the change: sent once it has. */
const keepWhenConfirmed = new Set<string>();

export const useAgent = create<AgentStore>((set, get) => ({
  projectId: null,
  changes: [],
  presence: null,
  outside: [],
  connected: false,

  load: async (projectId) => {
    set((s) => (s.projectId === projectId ? {} : { projectId, changes: [], presence: null, connected: false }));
    let list: AgentChange[];
    try {
      list = await api.get<AgentChange[]>(`/agent-ui/${projectId}/changes`);
    } catch {
      return; // no marks is the state before an agent ever connected; the next change reads again
    }
    if (get().projectId !== projectId) return;
    // A change this window has just applied stays until the backend has recorded it.
    set((s) => ({
      changes: [...list, ...s.changes.filter((c) => unconfirmed.has(c.id) && !list.some((x) => x.id === c.id))],
      connected: s.connected || list.length > 0,
    }));
    for (const c of list) if (unconfirmed.has(c.id)) get().confirmed(c.id); // recorded, its event missed
  },

  leave: () => {
    unconfirmed.clear();
    keepWhenConfirmed.clear();
    set({ projectId: null, changes: [], presence: null, outside: [], connected: false });
  },

  add: (change, local = false) => {
    if (local) unconfirmed.add(change.id);
    set((s) => (s.changes.some((c) => c.id === change.id) ? {} : { changes: [...s.changes, change], connected: true }));
  },

  confirmed: (id, recorded = true) => {
    unconfirmed.delete(id);
    if (keepWhenConfirmed.delete(id) && recorded) get().keep(id);
  },

  setOutside: (path, changes) => set((s) => ({ outside: [...s.outside.filter((c) => c.path !== path), ...changes] })),

  retargetOutside: (from, to) => {
    const follow = (c: AgentChange) => {
      const path = movedPath(c.path, from, to);
      return path === null ? c : { ...c, path };
    };
    set((s) => ({ outside: s.outside.map(follow), changes: s.changes.map(follow) }));
  },

  pruneOutside: (isOpen) => {
    if (get().outside.every((c) => isOpen(c.path))) return; // no state change: nobody is told
    set((s) => ({ outside: s.outside.filter((c) => isOpen(c.path)) }));
  },

  remove: (id) =>
    set((s) =>
      isOutside(id)
        ? { outside: s.outside.filter((c) => c.id !== id) }
        : s.changes.some((c) => c.id === id)
          ? { changes: s.changes.filter((c) => c.id !== id) }
          : {},
    ),

  keep: async (id) => {
    if (isOutside(id)) {
      get().remove(id); // nothing records it: keeping is forgetting the mark
      return true;
    }
    if (unconfirmed.has(id)) {
      keepWhenConfirmed.add(id); // the backend would not know it yet
      return true;
    }
    try {
      await api.post(`/agent-ui/changes/${id}/keep`);
      get().remove(id);
      return true;
    } catch (e) {
      notify({ text: message(e) }); // the mark stays: the change is still pending
      return false;
    }
  },

  undo: async (id) => {
    if (isOutside(id)) return true; // the editor puts the old text back (marks.ts undoOutside)
    try {
      await api.post(`/agent-ui/changes/${id}/undo`);
      get().remove(id);
      return true;
    } catch (e) {
      notify({ text: message(e) });
      return false;
    }
  },

  keepAll: async () => {
    const { projectId } = get();
    if (!projectId) return;
    try {
      const { kept } = await api.post<{ kept: string[] }>(`/agent-ui/${projectId}/keep-all`);
      for (const id of kept) get().remove(id);
    } catch (e) {
      notify({ text: message(e) });
    }
  },

  undoAll: async () => {
    const { projectId } = get();
    if (!projectId) return;
    try {
      const { undone, skipped } = await api.post<{ undone: string[]; skipped: unknown[] }>(`/agent-ui/${projectId}/undo-all`);
      for (const id of undone) get().remove(id);
      if (skipped.length > 0) {
        const n = skipped.length;
        notify({ text: `${n} ${n === 1 ? "change couldn't be undone because its text has changed" : "changes couldn't be undone because their text has changed"} since.` });
      }
    } catch (e) {
      notify({ text: message(e) });
    }
  },
}));
