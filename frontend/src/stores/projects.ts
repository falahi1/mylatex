import { useMemo } from "react";
import { create } from "zustand";
import { api, ApiError } from "../api/client";
import { events } from "../api/events";
import type { BuildSummary, DraftSummary, MainFileOut, ProfileOut, ProjectOut, TexStatus } from "../api/types";
import { enterProject } from "../restore";
import { useAppNotices } from "./appNotices";
import { useConnection } from "./connection";
import { flushDrafts } from "./editor";

interface ProjectsStore {
  projects: ProjectOut[];
  /** True once the first list has arrived. */
  loaded: boolean;
  tex: TexStatus | null;
  texChecking: boolean;
  /** Why the last TeX check failed; null when it worked or none has run. */
  texError: string | null;
  /** Unsaved drafts per project id. */
  drafts: Record<string, number>;
  /** Newest build per project id; null when the project was never built. */
  lastBuild: Record<string, BuildSummary | null>;
  /** The project this window has open, or null while the list is shown. */
  current: string | null;
  load: () => Promise<void>;
  loadTex: () => Promise<void>;
  recheckTex: () => Promise<void>;
  pin: (id: string, on: boolean) => Promise<void>;
  openInWindow: (id: string, newWindow: boolean) => Promise<void>;
  /** Back to the project list in this window. */
  closeProject: () => void;
  /**
   * PATCH /projects/{id} with trust, default_root (adds that file as a main file if needed and selects it) or
   * selected_profile_id (selects the profile and its main file); the list takes the answer.
   */
  patchProject: (id: string, changes: { trust?: string; default_root?: string; selected_profile_id?: string }) => Promise<void>;
  /** GET /projects/{id}: after a main file or profile change. */
  refresh: (id: string) => Promise<void>;
  /** POST /projects/{id}/relink, then enters the project like a restart, so its drafts are checked and restored. */
  relink: (id: string, newPath: string, sameProject: boolean) => Promise<void>;
  rename: (id: string, name: string) => Promise<ProjectOut>;
  /** Copies the project beside the original, reloads the list and returns the copy. */
  duplicate: (id: string) => Promise<ProjectOut>;
  /** DELETE /projects/{id}: "forget" keeps the files, "delete" moves the folders to the Recycle Bin. */
  remove: (id: string, mode: "forget" | "delete", discardDrafts: boolean) => Promise<void>;
  reveal: (id: string) => Promise<void>;
  revealOutput: (id: string) => Promise<void>;
}

const messageOf = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");

function replace(list: ProjectOut[], p: ProjectOut): ProjectOut[] {
  return list.map((x) => (x.id === p.id ? p : x));
}

async function newestBuild(id: string): Promise<BuildSummary | null> {
  const rows = await api.get<BuildSummary[]>(`/projects/${id}/builds?limit=1`);
  return rows[0] ?? null;
}

export const useProjects = create<ProjectsStore>((set) => ({
  projects: [],
  loaded: false,
  tex: null,
  texChecking: false,
  texError: null,
  drafts: {},
  lastBuild: {},
  current: null,

  load: async () => {
    const [projects, drafts] = await Promise.all([
      api.get<ProjectOut[]>("/projects"),
      api.get<DraftSummary[]>("/drafts").catch(() => [] as DraftSummary[]),
    ]);
    const counts: Record<string, number> = {};
    for (const d of drafts) counts[d.project_id] = (counts[d.project_id] ?? 0) + 1;
    set({ projects, loaded: true, drafts: counts });
    const live = projects.filter((p) => !p.missing);
    const rows = await Promise.allSettled(live.map((p) => newestBuild(p.id)));
    const lastBuild: Record<string, BuildSummary | null> = {};
    live.forEach((p, i) => {
      const r = rows[i];
      if (r.status === "fulfilled") lastBuild[p.id] = r.value;
    });
    set({ lastBuild });
  },

  loadTex: async () => {
    set({ texChecking: true });
    try {
      set({ tex: await api.get<TexStatus>("/tex/status"), texError: null });
    } catch (e) {
      set({ texError: messageOf(e) });
      throw e;
    } finally {
      set({ texChecking: false });
    }
  },

  // Takes about 8 s: the bar shows "Checking TeX…" meanwhile.
  recheckTex: async () => {
    set({ texChecking: true });
    try {
      set({ tex: await api.get<TexStatus>("/tex/status?refresh=true"), texError: null });
    } catch (e) {
      set({ texError: messageOf(e) });
      throw e;
    } finally {
      set({ texChecking: false });
    }
  },

  pin: async (id, on) => {
    const p = await api.patch<ProjectOut>(`/projects/${id}`, { pinned: on });
    set((s) => ({ projects: replace(s.projects, p) }));
  },

  openInWindow: async (id, newWindow) => {
    if (newWindow) {
      window.open(`/?project=${encodeURIComponent(id)}`, "_blank");
      return;
    }
    // Like a restart: POST /projects/open, the drafts check, then the project's tabs come back.
    await enterProject(id);
  },

  closeProject: () => set({ current: null }),

  patchProject: async (id, changes) => {
    const p = await api.patch<ProjectOut>(`/projects/${id}`, changes);
    set((s) => ({ projects: replace(s.projects, p) }));
  },

  refresh: async (id) => {
    const p = await api.get<ProjectOut>(`/projects/${id}`);
    set((s) => ({ projects: replace(s.projects, p) }));
  },

  relink: async (id, newPath, sameProject) => {
    const p = await api.post<ProjectOut>(`/projects/${id}/relink`, { new_path: newPath, same_project: sameProject });
    set((s) => ({ projects: replace(s.projects, p) }));
    const build = await newestBuild(id).catch(() => undefined);
    if (build !== undefined) set((s) => ({ lastBuild: { ...s.lastBuild, [id]: build } }));
    // Spec 9: restore continues after Locate…. The project opens in this window and its drafts go through the restore check.
    try {
      await enterProject(id);
    } catch (e) {
      const why = e instanceof Error ? ` ${e.message}` : "";
      throw new Error(`The folder was found, but the project could not be opened.${why} Try Open project from the list.`);
    }
  },

  rename: async (id, name) => {
    const p = await api.post<ProjectOut>(`/projects/${id}/rename`, { name });
    set((s) => ({ projects: replace(s.projects, p) }));
    return p;
  },

  duplicate: async (id) => {
    const p = await api.post<ProjectOut>(`/projects/${id}/duplicate`);
    await useProjects.getState().load();
    return p;
  },

  remove: async (id, mode, discardDrafts) => {
    await api.del(`/projects/${id}?mode=${mode}&discard_drafts=${discardDrafts}`);
    set((s) => ({ projects: s.projects.filter((x) => x.id !== id) }));
    await useProjects.getState().load().catch(() => {});
  },

  reveal: async (id) => {
    await api.post(`/projects/${id}/reveal`);
  },

  revealOutput: async (id) => {
    await api.post(`/projects/${id}/reveal-output`);
  },
}));

// Live events are not replayed after the socket drops, so reload when the connection comes back.
useConnection.subscribe((s, prev) => {
  if (s.state === "connected" && prev.state !== "connected" && useProjects.getState().loaded) {
    const { load, loadTex } = useProjects.getState();
    void load().catch(() => {});
    void loadTex().catch(() => {});
  }
});

// A restarted backend watches no project until a window opens it again; without this, file.changed,
// file.tree_changed and project.missing would never arrive for the project this window has open.
useConnection.subscribe((s, prev) => {
  if (s.state !== "connected" || prev.state === "connected") return;
  const { current, projects } = useProjects.getState();
  const p = projects.find((x) => x.id === current);
  if (!p || p.missing) return;
  // By id, not /projects/open: a project another window removed meanwhile must stay removed.
  api.post(`/projects/${p.id}/watch`).catch((e) => {
    if (e instanceof ApiError && e.code === "not_found") void leaveGone(p.id, "removed");
  });
});

const GONE = {
  removed: "This project was removed from the list in another window.",
  deleted: "This project was deleted in another window.",
};

/** Another window removed or deleted the project open here: the drafts go first, then the window returns to the list. */
async function leaveGone(id: string, kind: keyof typeof GONE) {
  await flushDrafts().catch(() => false);
  if (useProjects.getState().current !== id) return;
  useProjects.getState().closeProject();
  useAppNotices.setState({ gone: GONE[kind] });
}

// Rename, Duplicate, Remove, Delete, Relink or a PATCH in any window: every window reloads its list, which also
// brings the open project's new name and path.
events.subscribe("projects.changed", (e) => {
  if (e.project_id === useProjects.getState().current && (e.kind === "removed" || e.kind === "deleted")) {
    void leaveGone(e.project_id, e.kind);
  }
  // A main file, profile or selection changed: only that project's menu needs the new state.
  if (e.kind === "main_files") void useProjects.getState().refresh(e.project_id).catch(() => {});
  else void useProjects.getState().load().catch(() => {});
});

// A file added or deleted by another program (an agent's shell, Explorer) may be a main file: the menu's
// "missing" mark is read with the project, so read it again. Only projects with main files need it.
events.subscribe("file.tree_changed", (e) => {
  const p = useProjects.getState().projects.find((x) => x.id === e.project_id);
  if (p && p.main_files.length > 0) void useProjects.getState().refresh(e.project_id).catch(() => {});
});

// The "left in another window" banner belongs to the list it sent the window back to.
useProjects.subscribe((s, prev) => {
  if (s.current !== null && prev.current === null && useAppNotices.getState().gone) useAppNotices.setState({ gone: null });
});

events.subscribe("tex.status", ({ tools, package_db_ok, ready, auto_install, checked_at }) => {
  useProjects.setState({ tex: { tools, package_db_ok, ready, auto_install, checked_at } });
});

events.subscribe("project.missing", (e) => {
  useProjects.setState((s) => ({
    projects: s.projects.map((p) => (p.id === e.project_id ? { ...p, missing: true } : p)),
  }));
});

events.subscribe("build.finished", (e) => {
  useProjects.setState((s) => ({
    lastBuild: { ...s.lastBuild, [e.project_id]: { status: e.status, created_at: e.ts, finished_at: e.ts } },
  }));
});

/** The selected main file and profile of a project (from its ProjectOut), or nulls. */
export function selectionOf(p: ProjectOut | undefined): { mainFile: MainFileOut | null; profile: ProfileOut | null } {
  const mainFile = p?.main_files.find((m) => m.id === p.selected?.root_id) ?? null;
  const profile = mainFile?.profiles.find((x) => x.id === p?.selected?.profile_id) ?? mainFile?.profiles[0] ?? null;
  return { mainFile, profile };
}

/** The project's selected main file and profile. */
export function useSelection(projectId: string) {
  const p = useProjects((s) => s.projects.find((x) => x.id === projectId));
  return useMemo(() => selectionOf(p), [p]);
}

/** "slides.tex", or "slides.tex (Handout)" when the main file has more than one profile; null when unknown. */
export function pairName(p: ProjectOut | undefined, rootId: string, profileId: string): string | null {
  const main = p?.main_files.find((m) => m.id === rootId);
  const profile = main?.profiles.find((x) => x.id === profileId);
  if (!main || !profile) return null;
  return main.profiles.length > 1 ? `${main.rel_path} (${profile.name})` : main.rel_path;
}
