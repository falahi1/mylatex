import { create } from "zustand";
import { api, ApiError } from "../api/client";
import { events } from "../api/events";
import type { EventOf, Problem } from "../api/types";
import { useConnection } from "./connection";
import { needsDecision, useEditor } from "./editor";
import { pairName, selectionOf, useProjects } from "./projects";
import { movedPath, nameOf } from "./editorShared";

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

/** A main file and one of its profiles: builds are shown per pair (spec 3.1, "Switching"). */
export interface Pair {
  rootId: string;
  profileId: string;
}

export interface BuildStore {
  projectId: string | null;
  /** The selected pair's: "building" while a build of it (or one not yet known to be another's) runs. */
  state: BuildState;
  buildId: string | null;
  /** The pair of the build shown; null when none is. */
  pair: Pair | null;
  /**
   * The project's running build, whichever main file and profile it is of (one runs at a time per project, and a
   * Compile cancels it): Stop, the progress bar and "Building…" follow it, not the selection. `pair` is null until
   * it is known whose build it is.
   */
  running: Running | null;
  /** The project has a finished build, of any main file or profile. */
  projectBuilt: boolean;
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
  /** Builds the selected profile, or the one given (a Problems action acts on the profile its build used). */
  compile: (profileId?: string) => Promise<void>;
  stop: () => Promise<void>;
  /** Throws a message to show when the project's output can't be cleaned now. */
  clean: () => Promise<void>;
  setPages: (pages: number) => void;
  dismissNotice: () => void;
}

export interface Running {
  buildId: string;
  pair: Pair | null;
  pass: { tool: string; n: number } | null;
  /** Date.now() when the build was first seen. */
  startedAt: number;
}

/** backend BuildOut (GET /projects/{id}/builds, GET /builds/{id}) */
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
  /** null for a build from before profiles: it matches no selection. */
  root_id: string | null;
  profile_id: string | null;
}

const ACTIVE = new Set(["queued", "preparing", "running", "parsing"]);
const isSuccess = (status: string) => status === "succeeded" || status === "succeeded_with_warnings";
const MAX_LOG_CHARS = 2_000_000;
const HISTORY = 20;
export const CLEAN_REFUSAL = "Stop the build first, then clean.";

const EMPTY = {
  state: "never" as BuildState,
  buildId: null,
  pair: null,
  pass: null,
  startedAt: null,
  finished: null,
  lastGoodPdfUrl: null,
  lastGoodAt: null,
  log: "",
  problems: [] as Problem[],
};

const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");
const keyOf = (p: Pair | null | undefined) => (p ? `${p.rootId}/${p.profileId}` : null);
const pairOfRow = (r: BuildRow): Pair | null => (r.root_id && r.profile_id ? { rootId: r.root_id, profileId: r.profile_id } : null);

type Move = { from: string; to: string };
/** The problems with their files at the new paths; those of other files, and a list none of them is in, stay the same objects. */
function followed(problems: Problem[], moves: Move[]): Problem[] {
  const next = problems.map((p) =>
    moves.reduce((q, m) => {
      const file = q.file && movedPath(q.file, m.from, m.to);
      return file ? { ...q, file } : q;
    }, p),
  );
  return next.some((p, i) => p !== problems[i]) ? next : problems;
}

/** The latest finished build of one pair, and its newest PDF still kept. */
interface View {
  pair: Pair;
  state: "built" | "failed";
  buildId: string;
  finished: Finished;
  lastGoodPdfUrl: string | null;
  lastGoodAt: string | null;
  log: string;
  problems: Problem[];
  /** The stored log and problems have arrived. */
  loaded: boolean;
}

/** The project's running build: one at a time, a newer one replaces it. */
interface Active {
  buildId: string;
  pass: { tool: string; n: number } | null;
  startedAt: number;
  log: string;
}

function finishedOf(r: BuildRow): Finished {
  const end = r.finished_at ?? r.created_at;
  const begun = r.started_at ?? r.created_at;
  return { at: end, durationMs: Math.max(0, Date.parse(end) - Date.parse(begun)), errors: r.error_count, warnings: r.warning_count };
}

function selectedPair(projectId: string | null): Pair | null {
  const { mainFile, profile } = selectionOf(useProjects.getState().projects.find((p) => p.id === projectId));
  return mainFile && profile ? { rootId: mainFile.id, profileId: profile.id } : null;
}

export const useBuild = create<BuildStore>((set, get) => {
  /** Per pair key: the latest finished build. */
  let views = new Map<string, View>();
  /** Each build's pair once known (null: a build from before profiles). */
  let pairs = new Map<string, Pair | null>();
  let lookups = new Map<string, Promise<void>>();
  let active: Active | null = null;
  let built = false;
  /** Counts live changes, so a slow load never overwrites a newer event. */
  let version = 0;
  /** Counts project entries, so an answer for the project left behind is dropped. */
  let generation = 0;
  let shownKey: string | null = null;
  /** Builds whose stored log and problems are being fetched. */
  let fetching = new Set<string>();
  /** The moves in this project since it was entered: problems on their way may still name the old paths. */
  let moves: Move[] = [];

  const mine = (projectId: string) => get().projectId === projectId;
  /** A running build is shown for the selected pair, and while it is not yet known whose it is. */
  const activeShown = (sel: string | null) => active !== null && (!pairs.has(active.buildId) || keyOf(pairs.get(active.buildId)) === sel);

  /** Puts the selected pair's builds in the store's fields. */
  function show() {
    const running = active
      ? { buildId: active.buildId, pair: pairs.get(active.buildId) ?? null, pass: active.pass, startedAt: active.startedAt }
      : null;
    const sel = keyOf(selectedPair(get().projectId));
    shownKey = sel;
    const v = sel ? views.get(sel) : undefined;
    const base = v
      ? {
          state: v.state as BuildState,
          buildId: v.buildId,
          pair: v.pair,
          finished: v.finished,
          lastGoodPdfUrl: v.lastGoodPdfUrl,
          lastGoodAt: v.lastGoodAt,
          log: v.log,
          problems: v.problems,
        }
      : { ...EMPTY };
    if (active && activeShown(sel)) {
      set({
        ...base,
        state: "building",
        buildId: active.buildId,
        pair: pairs.get(active.buildId) ?? null,
        pass: active.pass,
        startedAt: active.startedAt,
        log: active.log,
        problems: [],
        projectBuilt: built,
        running,
      });
      return;
    }
    set({ ...base, pass: null, startedAt: null, projectBuilt: built, running });
    if (v && !v.loaded && !fetching.has(v.buildId)) void settle(v);
  }

  /** Learns whose build it is (the events don't say), then shows again. */
  function lookUp(buildId: string) {
    if (pairs.has(buildId) || lookups.has(buildId)) return;
    const gen = generation;
    const done = api
      .get<BuildRow>(`/builds/${buildId}`)
      .then(pairOfRow)
      // Unknown: taken as the selected pair's, so the user's own build is never hidden.
      .catch(() => selectedPair(get().projectId))
      .then((pair) => {
        if (gen !== generation) return;
        if (!pairs.has(buildId)) pairs.set(buildId, pair);
        if (active?.buildId === buildId) show();
      });
    lookups.set(buildId, done);
  }

  /** A build we hadn't seen began: it replaces whatever was running. */
  function begin(buildId: string) {
    if (active?.buildId === buildId) return;
    version++;
    active = { buildId, pass: null, startedAt: Date.now(), log: "" };
    lookUp(buildId);
    show();
  }

  /** The stored log and problems of a finished build. */
  async function settle(v: View) {
    const { buildId } = v;
    const key = keyOf(v.pair)!;
    fetching.add(buildId);
    const gen = generation;
    const seen = moves.length;
    const [log, problems] = await Promise.all([
      api.getText(`/builds/${buildId}/log`).catch(() => null),
      api.get<Problem[]>(`/builds/${buildId}/problems`).catch(() => null),
    ]);
    if (gen !== generation) return;
    fetching.delete(buildId);
    // The view may have been made again meanwhile (a reload after a reconnect): the answer goes to the current one.
    const cur = views.get(key);
    if (cur?.buildId !== buildId) return;
    if (log !== null) cur.log = log;
    if (problems) cur.problems = followed(problems, moves.slice(seen));
    cur.loaded = true;
    if (key === shownKey && !activeShown(shownKey)) set({ log: cur.log, problems: cur.problems });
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
    const latest = new Map<string, BuildRow>();
    const good = new Map<string, BuildRow>();
    built = false;
    for (const r of rows) {
      const pair = pairOfRow(r);
      pairs.set(r.id, pair);
      // A cancelled build left nothing behind: the one before it is what the pair shows.
      if (ACTIVE.has(r.status) || r.status === "cancelled") continue;
      built = true;
      const key = keyOf(pair);
      if (!key) continue;
      if (!latest.has(key)) latest.set(key, r);
      if (!good.has(key) && isSuccess(r.status) && r.has_pdf) good.set(key, r);
    }
    const before = views;
    views = new Map();
    for (const [key, r] of latest) {
      const g = good.get(key);
      const old = before.get(key);
      const same = old?.buildId === r.id && old.loaded;
      views.set(key, {
        pair: pairOfRow(r)!,
        state: isSuccess(r.status) ? "built" : "failed",
        buildId: r.id,
        finished: same ? old.finished : finishedOf(r),
        lastGoodPdfUrl: g ? `/api/v1/builds/${g.id}/pdf` : null,
        lastGoodAt: g?.finished_at ?? null,
        log: same ? old.log : "",
        problems: same ? old.problems : [],
        loaded: same,
      });
    }
    const running = rows.find((r) => ACTIVE.has(r.status));
    if (!running) active = null;
    else {
      const startedAt = Date.parse(running.started_at ?? running.created_at);
      // Output is not replayed after a reconnect: the build being watched keeps what was streamed.
      active = active?.buildId === running.id ? { ...active, startedAt } : { buildId: running.id, pass: null, startedAt, log: "" };
    }
    show();
  }

  function finish(e: EventOf<"build.finished">) {
    const buildId = e.build_id;
    version++;
    if (e.status === "cancelled") {
      active = null;
      show();
      return;
    }
    built = true;
    const ok = isSuccess(e.status);
    const apply = () => {
      const pair = pairs.get(buildId) ?? null;
      const key = keyOf(pair);
      if (pair && key) {
        const old = views.get(key);
        // Only one preview is kept per project: a new one replaces every other pair's.
        if (ok && e.pdf_url) for (const v of views.values()) v.lastGoodPdfUrl = v.lastGoodAt = null;
        views.set(key, {
          pair,
          state: ok ? "built" : "failed",
          buildId,
          finished: { at: e.ts, durationMs: e.duration_ms, errors: e.error_count, warnings: e.warning_count },
          lastGoodPdfUrl: ok && e.pdf_url ? e.pdf_url : (old?.lastGoodPdfUrl ?? null),
          lastGoodAt: ok && e.pdf_url ? e.ts : (old?.lastGoodAt ?? null),
          log: active?.buildId === buildId ? active.log : "",
          problems: [],
          loaded: false,
        });
      }
      if (active?.buildId === buildId) active = null;
      show();
    };
    if (pairs.has(buildId)) apply();
    else {
      // Still building in the window until it is known whose build it was.
      const gen = generation;
      lookUp(buildId);
      void lookups.get(buildId)?.then(() => gen === generation && apply());
    }
  }

  events.subscribe("build.queued", (e) => {
    if (e.project_id === get().projectId) begin(e.build_id);
  });
  events.subscribe("build.started", (e) => {
    if (e.project_id === get().projectId) begin(e.build_id);
  });
  events.subscribe("build.pass", (e) => {
    if (!active || e.build_id !== active.buildId) return;
    active.pass = { tool: e.tool, n: e.pass };
    const running = get().running;
    if (running?.buildId === e.build_id) set({ running: { ...running, pass: active.pass } });
    if (get().buildId === e.build_id && get().state === "building") set({ pass: active.pass });
  });
  events.subscribe("build.output", (e) => {
    if (!active || e.build_id !== active.buildId) return;
    active.log = (active.log + e.chunk).slice(-MAX_LOG_CHARS);
    if (get().buildId === e.build_id && get().state === "building") set({ log: active.log });
  });
  events.subscribe("build.finished", (e) => {
    if (e.project_id !== get().projectId || e.build_id !== active?.buildId) return;
    finish(e);
  });

  // Problems of finished builds follow a moved file, so that one opens the file where it is now.
  events.subscribe("files.moved", (e) => {
    if (e.project_id !== get().projectId) return;
    moves.push(...e.moves);
    for (const v of views.values()) {
      const old = v.problems;
      v.problems = followed(old, e.moves);
      if (v.problems !== old && get().problems === old) set({ problems: v.problems });
    }
  });

  // Another main file or profile selected (here, in another window, or by a build): its builds are shown.
  useProjects.subscribe(() => {
    const { projectId } = get();
    if (projectId && keyOf(selectedPair(projectId)) !== shownKey) show();
  });

  // Events are not replayed after a reconnect: look at the project's builds again.
  useConnection.subscribe((s, prev) => {
    const { projectId } = get();
    if (s.state === "connected" && prev.state !== "connected" && projectId) void load(projectId);
  });

  function reset() {
    version++;
    generation++;
    views = new Map();
    pairs = new Map();
    lookups = new Map();
    fetching = new Set();
    moves = [];
    active = null;
    built = false;
    shownKey = null;
  }

  return {
    projectId: null,
    ...EMPTY,
    projectBuilt: false,
    running: null,
    notice: null,
    enter: async (projectId) => {
      reset();
      set({ projectId, ...EMPTY, projectBuilt: false, running: null, notice: null });
      shownKey = keyOf(selectedPair(projectId));
      await load(projectId);
    },
    leave: () => {
      reset();
      set({ projectId: null, ...EMPTY, projectBuilt: false, running: null, notice: null });
    },
    compile: async (profileId) => {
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
        const project = useProjects.getState().projects.find((p) => p.id === projectId);
        const id = profileId ?? selectionOf(project).profile?.id;
        const r = await api.post<{ build_id?: string } | undefined>(`/projects/${projectId}/builds`, id ? { profile_id: id } : undefined);
        // Its pair is known now: the build shows without asking whose it is.
        const root = project?.main_files.find((m) => m.profiles.some((x) => x.id === id));
        if (r?.build_id && id && root && mine(projectId) && !pairs.has(r.build_id)) {
          pairs.set(r.build_id, { rootId: root.id, profileId: id });
          if (active?.buildId === r.build_id) show();
        }
      } catch (e) {
        if (mine(projectId)) set({ notice: messageOf(e) });
      }
    },
    stop: async () => {
      // The project's running build, whichever main file and profile is selected.
      const buildId = get().running?.buildId;
      if (!buildId) return;
      try {
        await api.post(`/builds/${buildId}/cancel`);
      } catch (e) {
        set({ notice: messageOf(e) });
      }
    },
    clean: async () => {
      const { projectId, running } = get();
      if (!projectId) return;
      if (running) throw new Error(CLEAN_REFUSAL);
      try {
        await api.post(`/projects/${projectId}/clean`);
      } catch (e) {
        if (e instanceof ApiError && e.code === "conflict") throw new Error(CLEAN_REFUSAL);
        throw e;
      }
    },
    setPages: (pages) =>
      set((s) => {
        if (!s.finished) return {};
        const v = shownKey ? views.get(shownKey) : undefined;
        if (v && v.buildId === s.buildId) v.finished = { ...v.finished, pages };
        return { finished: { ...s.finished, pages } };
      }),
    dismissNotice: () => set({ notice: null }),
  };
});

/**
 * The project's running build, and the name of its main file and profile ("slides.tex (Handout)") when it is not
 * the selected pair's, so the top bar and status bar can say whose build Stop would stop.
 */
export function useRunning() {
  const running = useBuild((s) => s.running);
  const project = useProjects((s) => s.projects.find((p) => p.id === useBuild.getState().projectId));
  const { mainFile, profile } = selectionOf(project);
  const pair = running?.pair;
  const elsewhere =
    pair && (pair.rootId !== mainFile?.id || pair.profileId !== profile?.id)
      ? (pairName(project, pair.rootId, pair.profileId) ?? "another main file")
      : null;
  return { running, elsewhere };
}

/** The commands the editor screen's keys, menus and palette call. */
export function compileProject() {
  void useBuild.getState().compile();
}

export function stopBuild() {
  void useBuild.getState().stop();
}
