import { create } from "zustand";
import { api, ApiError } from "../api/client";
import { events } from "../api/events";
import type { Problem } from "../api/types";
import { useConnection } from "./connection";
import { needsDecision, useEditor } from "./editor";
import { selectionOf, useProjects } from "./projects";
import { nameOf } from "./editorShared";

export type BuildState = "never" | "building" | "built" | "failed";

export interface Finished {
  /** ISO time the build ended. */
  at: string;
  durationMs: number;
  errors: number;
  warnings: number;
  /** Set by the PDF pane once it has opened the PDF. */
  pages?: number;
}

export interface BuildStore {
  projectId: string | null;
  state: BuildState;
  buildId: string | null;
  /** The backend sends the pass number and the tool, not a total. */
  pass: { tool: string; n: number } | null;
  /** Date.now() when the current build was first seen. */
  startedAt: number | null;
  finished: Finished | null;
  lastGoodPdfUrl: string | null;
  lastGoodAt: string | null;
  log: string;
  problems: Problem[];
  /** The last compile or stop failure, shown until dismissed. */
  notice: string | null;
  enter: (projectId: string) => Promise<void>;
  leave: () => void;
  compile: () => Promise<void>;
  stop: () => Promise<void>;
  /** Throws a message to show when the project's output can't be cleaned now. */
  clean: () => Promise<void>;
  setPages: (pages: number) => void;
  dismissNotice: () => void;
}

/** backend BuildOut (GET /projects/{id}/builds) */
interface BuildRow {
  id: string;
  status: string;
  failure_code: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_count: number;
  warning_count: number;
  has_pdf: boolean;
}

const ACTIVE = new Set(["queued", "preparing", "running", "parsing"]);
const isSuccess = (status: string) => status === "succeeded" || status === "succeeded_with_warnings";
const MAX_LOG_CHARS = 2_000_000;
const HISTORY = 20;
export const CLEAN_REFUSAL = "Stop the build first, then clean.";

const EMPTY = {
  state: "never" as BuildState,
  buildId: null,
  pass: null,
  startedAt: null,
  finished: null,
  lastGoodPdfUrl: null,
  lastGoodAt: null,
  log: "",
  problems: [] as Problem[],
};

const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");

type Snapshot = Pick<BuildStore, "state" | "finished" | "log" | "problems">;

export const useBuild = create<BuildStore>((set, get) => {
  /** What to return to if the build now running is cancelled. */
  let previous: Snapshot = { state: "never", finished: null, log: "", problems: [] };
  /** Counts live changes, so a slow load never overwrites a newer event. */
  let version = 0;

  const mine = (projectId: string) => get().projectId === projectId;

  /** A build we hadn't seen began: it replaces whatever was shown. */
  function begin(buildId: string) {
    const s = get();
    if (s.buildId === buildId && s.state === "building") return;
    version++;
    if (s.state !== "building") previous = { state: s.state, finished: s.finished, log: s.log, problems: s.problems };
    set({ state: "building", buildId, pass: null, startedAt: Date.now(), log: "", problems: [] });
  }

  /** The stored log and problems of a build that ended; ignored if another build has taken over. */
  async function settle(buildId: string) {
    const [log, problems] = await Promise.all([
      api.getText(`/builds/${buildId}/log`).catch(() => null),
      api.get<Problem[]>(`/builds/${buildId}/problems`).catch(() => null),
    ]);
    if (get().buildId !== buildId || get().state === "building") return;
    set({ ...(log !== null ? { log } : {}), ...(problems ? { problems } : {}) });
  }

  async function load(projectId: string) {
    const seen = version;
    let rows: BuildRow[];
    try {
      rows = await api.get<BuildRow[]>(`/projects/${projectId}/builds?limit=${HISTORY}`);
    } catch {
      return;
    }
    if (!mine(projectId) || version !== seen) return;
    // A cancelled build left nothing behind: the one before it is what the project shows.
    const latest = rows.find((r) => r.status !== "cancelled");
    const good = rows.find((r) => isSuccess(r.status) && r.has_pdf);
    const lastGood = {
      lastGoodPdfUrl: good ? `/api/v1/builds/${good.id}/pdf` : null,
      lastGoodAt: good?.finished_at ?? null,
    };
    if (!latest) {
      set({ ...EMPTY });
      return;
    }
    if (ACTIVE.has(latest.status)) {
      const startedAt = Date.parse(latest.started_at ?? latest.created_at);
      // Output is not replayed after a reconnect: the build being watched keeps what was streamed.
      if (get().buildId === latest.id && get().state === "building") {
        set({ ...lastGood, startedAt });
        return;
      }
      previous = { state: "never", finished: null, log: "", problems: [] };
      set({ ...EMPTY, ...lastGood, state: "building", buildId: latest.id, startedAt });
      return;
    }
    const end = latest.finished_at ?? latest.created_at;
    const begun = latest.started_at ?? latest.created_at;
    set({
      ...EMPTY,
      ...lastGood,
      state: isSuccess(latest.status) ? "built" : "failed",
      buildId: latest.id,
      finished: {
        at: end,
        durationMs: Math.max(0, Date.parse(end) - Date.parse(begun)),
        errors: latest.error_count,
        warnings: latest.warning_count,
      },
    });
    await settle(latest.id);
  }

  events.subscribe("build.queued", (e) => {
    if (e.project_id === get().projectId) begin(e.build_id);
  });
  events.subscribe("build.started", (e) => {
    if (e.project_id === get().projectId) begin(e.build_id);
  });
  events.subscribe("build.pass", (e) => {
    if (e.build_id === get().buildId) set({ pass: { tool: e.tool, n: e.pass } });
  });
  events.subscribe("build.output", (e) => {
    if (e.build_id !== get().buildId) return;
    set((s) => ({ log: (s.log + e.chunk).slice(-MAX_LOG_CHARS) }));
  });
  events.subscribe("build.finished", (e) => {
    const s = get();
    if (e.project_id !== s.projectId || e.build_id !== s.buildId) return;
    version++;
    if (e.status === "cancelled") {
      set({ ...previous, pass: null, startedAt: null });
      return;
    }
    const ok = isSuccess(e.status);
    set({
      state: ok ? "built" : "failed",
      pass: null,
      startedAt: null,
      finished: { at: e.ts, durationMs: e.duration_ms, errors: e.error_count, warnings: e.warning_count },
      ...(ok && e.pdf_url ? { lastGoodPdfUrl: e.pdf_url, lastGoodAt: e.ts } : {}),
    });
    void settle(e.build_id);
  });

  // Events are not replayed after a reconnect: look at the project's builds again.
  useConnection.subscribe((s, prev) => {
    const { projectId } = get();
    if (s.state === "connected" && prev.state !== "connected" && projectId) void load(projectId);
  });

  return {
    projectId: null,
    ...EMPTY,
    notice: null,
    enter: async (projectId) => {
      version++;
      previous = { state: "never", finished: null, log: "", problems: [] };
      set({ projectId, ...EMPTY, notice: null });
      await load(projectId);
    },
    leave: () => {
      version++;
      set({ projectId: null, ...EMPTY, notice: null });
    },
    compile: async () => {
      const projectId = get().projectId;
      if (!projectId || useConnection.getState().state === "down") return;
      set({ notice: null });
      try {
        // Compile writes every modified file first; a conflict waits for the user's choice in its tab, which is shown.
        if ((await useEditor.getState().saveAll()) === "conflict") {
          const path = needsDecision();
          if (path && mine(projectId)) {
            set({ notice: `Compile is waiting: ${nameOf(path)} needs a decision first.` });
            void useEditor.getState().open(path);
          }
          return;
        }
        // The selected profile, as the menu shows it; with none, the backend builds its selected pair.
        const { profile } = selectionOf(useProjects.getState().projects.find((p) => p.id === projectId));
        await api.post(`/projects/${projectId}/builds`, profile ? { profile_id: profile.id } : undefined);
      } catch (e) {
        if (mine(projectId)) set({ notice: messageOf(e) });
      }
    },
    stop: async () => {
      const { buildId, state } = get();
      if (state !== "building" || !buildId) return;
      try {
        await api.post(`/builds/${buildId}/cancel`);
      } catch (e) {
        set({ notice: messageOf(e) });
      }
    },
    clean: async () => {
      const { projectId, state } = get();
      if (!projectId) return;
      if (state === "building") throw new Error(CLEAN_REFUSAL);
      try {
        await api.post(`/projects/${projectId}/clean`);
      } catch (e) {
        if (e instanceof ApiError && e.code === "conflict") throw new Error(CLEAN_REFUSAL);
        throw e;
      }
    },
    setPages: (pages) => set((s) => (s.finished ? { finished: { ...s.finished, pages } } : {})),
    dismissNotice: () => set({ notice: null }),
  };
});

/** The commands the editor screen's keys, menus and palette call. */
export function compileProject() {
  void useBuild.getState().compile();
}

export function stopBuild() {
  void useBuild.getState().stop();
}
