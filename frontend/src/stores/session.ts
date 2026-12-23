import { create } from "zustand";
import { api } from "../api/client";
import type { Session, WindowState } from "../api/types";

const MIN_GAP_MS = 2000;

interface SessionStore {
  /** The windows as last read from, or written to, the backend. */
  windows: WindowState[];
  loaded: boolean;
  /** Reads the session, after writing what this window has not written yet. */
  load: () => Promise<Session | null>;
  /** Replaces this project's entry and schedules a write: at most one per 2 s, at once on pagehide. */
  setWindow: (state: WindowState) => void;
}

let lastWrite = 0;
let timer: ReturnType<typeof setTimeout> | null = null;
let dirty = false;
/** The write under way, or the last one. */
let writing: Promise<void> = Promise.resolve();
let warned = false;
/** This window's latest state: what the next write puts in its entry. */
let own: WindowState | null = null;
/** The project id of this window's entry as the backend has it, taken at the first change since the last write. */
let written: string | null | undefined;
/** The windows of the most recent GET: other windows' entries, for the pagehide write (which can't wait for a GET). */
let fetched: WindowState[] = [];
// This window's current project id; its session entry is the one that follows project switches.
const WINDOW_KEY = "studio.windowProject";

// window.open copies sessionStorage, so a window opened from another starts with the opener's id: it gets its own.
if (window.opener || new URLSearchParams(window.location.search).has("project")) sessionStorage.removeItem(WINDOW_KEY);

function warnOnce(e: unknown) {
  if (warned) return;
  warned = true;
  console.warn("Could not save the window layout", e);
}

/** `list` with this window's entry (found by `mine`, else by project) set to `state`; any other entry for the project goes. */
function merge(list: WindowState[], mine: string | null, state: WindowState): WindowState[] {
  let at = mine === null ? -1 : list.findIndex((w) => w.project_id === mine);
  if (at < 0) at = list.findIndex((w) => w.project_id === state.project_id);
  if (at < 0) return [...list, state];
  return list.flatMap((w, i) => (i === at ? [state] : w.project_id === state.project_id ? [] : [w]));
}

export const useSession = create<SessionStore>((set) => {
  /** Other windows write the session too: each write reads it first and replaces only this window's entry. */
  async function write(keepalive: boolean) {
    if (timer) clearTimeout(timer);
    timer = null;
    if (!dirty || !own) return;
    dirty = false;
    lastWrite = Date.now();
    if (keepalive) {
      // A page that is closing can't wait for a GET: the most recent one stands in. api.put has no keepalive option.
      const body = JSON.stringify({ windows: merge(fetched, written ?? null, own) });
      void fetch("/api/v1/session", { method: "PUT", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(warnOnce);
      return;
    }
    let current: WindowState[];
    try {
      current = (await api.get<{ session: Session | null }>("/session")).session?.windows ?? [];
    } catch (e) {
      dirty = true; // the pagehide write still carries it
      warnOnce(e);
      return;
    }
    fetched = current;
    const from = written ?? null;
    const windows = merge(current, from, own);
    written = undefined;
    set({ windows, loaded: true });
    try {
      await api.put("/session", { windows });
    } catch (e) {
      written ??= from; // the backend still has the old entry
      warnOnce(e);
    }
  }

  function schedule() {
    if (timer) return;
    timer = setTimeout(() => void (writing = write(false)), Math.max(0, lastWrite + MIN_GAP_MS - Date.now()));
  }

  window.addEventListener("pagehide", () => void write(true));

  return {
    windows: [],
    loaded: false,
    load: async () => {
      // The answer must hold this window's latest state.
      if (dirty) writing = writing.then(() => write(false));
      await writing;
      const r = await api.get<{ session: Session | null }>("/session");
      fetched = r.session?.windows ?? [];
      set({ windows: fetched, loaded: true });
      return r.session;
    },
    setWindow: (state) => {
      const mine = sessionStorage.getItem(WINDOW_KEY);
      if (written === undefined) written = mine;
      sessionStorage.setItem(WINDOW_KEY, state.project_id);
      own = state;
      set((s) => ({ windows: merge(s.windows, mine, state) }));
      dirty = true;
      schedule();
    },
  };
});
