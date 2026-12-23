import { create } from "zustand";
import { api } from "./api/client";
import type { AppStatus, DraftCheck, ProjectOut, TabState, WindowState } from "./api/types";
import { followMoves, useEditor, type EditorStore, type Tab, type TextFileOut } from "./stores/editor";
import { query } from "./stores/editorShared";
import { tabFromCheck, tabFromFile } from "./stores/editorRecovery";
import { useProjects } from "./stores/projects";
import { useSession } from "./stores/session";

/* Spec 9: a restart, or entering a project in this window, brings back its tabs, cursor, scroll and unsaved drafts. */

interface RestoreStore {
  /** The project whose restore has finished in this window; until then its saved tab list isn't written over. */
  ready: string | null;
  /** Files the crash notice counts, or null when it isn't shown. */
  notice: number | null;
}

export const useRestore = create<RestoreStore>(() => ({ ready: null, notice: null }));

/** The crash notice shows once per window, so a reload doesn't show it again for work that is still in the window. */
const NOTICE_SHOWN_KEY = "studio.crashNoticeShown";
/** The backend keeps at most 100 tabs per window. */
const MAX_TABS = 100;

/** This window's tabs as the session stores them (line and column are 1-based). */
export function sessionTabsOf(s: Pick<EditorStore, "tabs" | "active">): Pick<WindowState, "tabs" | "active_tab"> {
  const tabs: TabState[] = s.tabs.slice(0, MAX_TABS).map((t) => ({
    path: t.path,
    line: Math.max(1, t.cursor.line),
    column: Math.max(1, t.cursor.column),
    scroll_top: Math.max(0, t.scrollTop),
  }));
  return { tabs, active_tab: s.active };
}

/** Read again each time: another window may have moved the project's files since. Without an answer, what this window knows. */
async function savedWindow(projectId: string): Promise<WindowState | null> {
  await useSession.getState().load().catch(() => null);
  return useSession.getState().windows.find((w) => w.project_id === projectId) ?? null;
}

/** A tab for a file with no draft to restore; null when the file is gone or can't be read. */
async function cleanTab(projectId: string, path: string, unchecked: boolean): Promise<Tab | null> {
  try {
    const f = await api.get<TextFileOut>(`/projects/${projectId}/file?path=${query(path)}`);
    return tabFromFile(f, unchecked ? "unchecked" : undefined);
  } catch {
    return null;
  }
}

/**
 * Enters a project in this window: `POST /projects/open`, then the drafts check, then its tabs come back with
 * their cursor and scroll. `saved` is the window entry to restore from (default: the session's entry for the project).
 * Answers how many drafts came back.
 */
export async function enterProject(id: string, saved?: WindowState | null): Promise<number> {
  const known = useProjects.getState().projects.find((p) => p.id === id) ?? (await api.get<ProjectOut>(`/projects/${id}`));
  const opened = await api.post<ProjectOut>("/projects/open", { path: known.path });
  const pid = opened.id;
  const entry = saved === undefined ? await savedWindow(pid) : saved;

  useRestore.setState({ ready: null });
  useEditor.getState().enter(pid);
  const moves = followMoves();
  useProjects.setState((s) => ({
    current: pid,
    projects: s.projects.some((p) => p.id === pid) ? s.projects.map((p) => (p.id === pid ? opened : p)) : [...s.projects, opened],
  }));

  // A failed check opens nothing clean: the tabs wait, unchecked, with Retry (a keystroke could overwrite a draft).
  const checks = await api.post<DraftCheck[]>(`/projects/${pid}/drafts/check`).catch(() => null);
  if (useEditor.getState().projectId !== pid) return 0;
  if (checks?.some((c) => c.action === "folder_missing")) {
    // The list shows "Folder not found · N unsaved drafts kept"; the drafts stay until Locate….
    useProjects.setState((s) => ({ projects: s.projects.map((p) => (p.id === pid ? { ...p, missing: true } : p)) }));
    return 0;
  }

  const kept = (checks ?? []).filter((c) => c.action !== "drop");
  const paths = [...new Set([...(entry?.tabs ?? []).map((t) => t.path), ...kept.map((c) => c.path)])];
  // Files moved while these are read: read again, since their lines may have changed too.
  const build = async (): Promise<(Tab | null)[]> => {
    const since = followMoves();
    const built = await Promise.all(
      paths.map((path) => {
        const c = kept.find((x) => moves.now(x.path) === moves.now(path));
        return c ? { ...tabFromCheck(c), path: moves.now(path) } : cleanTab(pid, moves.now(path), checks === null);
      }),
    );
    return since.any() ? build() : built;
  };
  const tabs = (await build())
    .filter((t): t is Tab => t !== null)
    .map((t) => {
      const s = entry?.tabs.find((x) => moves.now(x.path) === t.path);
      return s ? { ...t, cursor: { line: s.line, column: s.column }, scrollTop: s.scroll_top } : t;
    });
  const active = entry?.active_tab ? moves.now(entry.active_tab) : null;
  useEditor.getState().restoreTabs(pid, tabs, active);
  if (useEditor.getState().projectId !== pid) return 0;
  useRestore.setState({ ready: pid });
  return kept.length;
}

/** The folder this window was opened on by `mylatex <folder>` (`?open=`), or null. */
export function folderToOpen(): string | null {
  return new URLSearchParams(window.location.search).get("open") || null;
}

/** Takes `?open=` out of the address (the rest stays), so a reload restores the window as usual. */
function forgetFolderToOpen(): void {
  const url = new URL(window.location.href);
  url.searchParams.delete("open");
  window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
}

/**
 * At start: the first window restores the session's first window; a window opened with `?project=` opens that
 * project (with its saved entry, if any). No session, a damaged one, or a project that won't open: the project list.
 * A window opened with `?open=` restores nothing: the Open folder flow opens that folder (App, which read it
 * before this runs), and the parameter leaves the address.
 */
export async function restoreWindow(): Promise<void> {
  if (folderToOpen()) {
    forgetFolderToOpen();
    return;
  }
  const param = new URLSearchParams(window.location.search).get("project");
  let windows: WindowState[] = [];
  try {
    windows = (await useSession.getState().load())?.windows ?? [];
  } catch {
    // No session to read: start on the project list.
  }
  const saved = param ? (windows.find((w) => w.project_id === param) ?? null) : (windows[0] ?? null);
  const id = param ?? saved?.project_id;
  if (!id) return;
  // The crash notice belongs to the window the app starts with, not to windows opened from it later.
  const status = param ? Promise.resolve(null) : api.get<AppStatus>("/app/status").catch(() => null);
  let restored: number;
  try {
    restored = await enterProject(id, saved);
  } catch {
    useProjects.getState().closeProject();
    return;
  }
  const s = await status;
  if (s?.previous_exit === "unclean" && restored > 0 && !sessionStorage.getItem(NOTICE_SHOWN_KEY)) {
    sessionStorage.setItem(NOTICE_SHOWN_KEY, "1");
    useRestore.setState({ notice: restored });
  }
}
