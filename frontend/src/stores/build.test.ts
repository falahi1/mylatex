import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { events } from "../api/events";
import { mockApi } from "../test/mockApi";
import { useConnection } from "./connection";
import { useEditor } from "./editor";
import { newTabId } from "./editorShared";
import { useBuild } from "./build";
import { useProjects } from "./projects";
import { mainFile, profile, project } from "../test/fixtures";

class MockSocket {
  static instances: MockSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  close() {}
}

let socket: MockSocket;
let seq = 0;
const emit = (type: string, payload: Record<string, unknown>) =>
  socket.onmessage!({ data: JSON.stringify({ type, ts: "2026-11-08T14:09:00+00:00", seq: ++seq, ...payload }) });
const finished = (id: string, status: string, over: Record<string, unknown> = {}) =>
  emit("build.finished", {
    build_id: id,
    project_id: "p1",
    status,
    failure_code: null,
    error_count: 0,
    warning_count: 0,
    pdf_url: status.startsWith("succeeded") ? `/api/v1/builds/${id}/pdf` : null,
    duration_ms: 3100,
    ...over,
  });
const started = (id: string) => emit("build.started", { build_id: id, project_id: "p1", engine: "pdflatex", root: "main.tex" });
const queued = (id: string) => emit("build.queued", { build_id: id, project_id: "p1" });

const baseRoutes = (extra: Record<string, unknown> = {}) => ({
  "GET /projects/p1/builds?limit=20": [],
  ...extra,
});
const text = (s: string) => () => new Response(s, { status: 200 });

beforeEach(async () => {
  vi.useFakeTimers();
  useProjects.setState({ projects: [project()], current: "p1" });
  vi.stubGlobal("WebSocket", MockSocket);
  MockSocket.instances = [];
  useConnection.getState().reportSuccess();
  events.connect();
  socket = MockSocket.instances[0];
  socket.onopen!();
});
afterEach(() => {
  useBuild.getState().leave();
  useEditor.getState().leave();
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function enter(extra: Record<string, unknown> = {}) {
  const api = mockApi(baseRoutes(extra));
  await useBuild.getState().enter("p1");
  return api;
}

test("build store: compile saves all first and stops on conflict", async () => {
  const api = await enter({ "POST /projects/p1/builds": { build_id: "b1" } });
  const saveAll = vi.spyOn(useEditor.getState(), "saveAll");
  saveAll.mockResolvedValueOnce("conflict");
  useEditor.setState({ saveAll });
  await useBuild.getState().compile();
  expect(saveAll).toHaveBeenCalledTimes(1);
  expect(api.keys()).not.toContain("POST /projects/p1/builds");

  saveAll.mockResolvedValueOnce("saved");
  await useBuild.getState().compile();
  expect(api.keys()).toContain("POST /projects/p1/builds");

  // A save that throws (the app is down, the file is locked) shows why and builds nothing.
  saveAll.mockRejectedValueOnce(new Error("The file is locked by another program."));
  const before = api.keys().length;
  await useBuild.getState().compile();
  expect(api.keys().length).toBe(before);
  expect(useBuild.getState().notice).toBe("The file is locked by another program.");
});

test("build store: a newer build replaces the running one", async () => {
  await enter();
  queued("b1");
  started("b1");
  emit("build.pass", { build_id: "b1", tool: "pdflatex", pass: 1 });
  expect(useBuild.getState()).toMatchObject({ state: "building", buildId: "b1", pass: { tool: "pdflatex", n: 1 } });
  emit("build.output", { build_id: "b1", chunk: "old " });
  queued("b2");
  expect(useBuild.getState()).toMatchObject({ state: "building", buildId: "b2", pass: null, log: "" });
  // The older build's own end and output no longer count.
  finished("b1", "cancelled");
  emit("build.output", { build_id: "b1", chunk: "stale" });
  emit("build.output", { build_id: "b2", chunk: "new" });
  expect(useBuild.getState()).toMatchObject({ state: "building", buildId: "b2", log: "new" });
});

test("build store: failed keeps the last good PDF", async () => {
  await enter();
  queued("b1");
  started("b1");
  mockApi(baseRoutes({ "GET /builds/b1/log": text("log one"), "GET /builds/b1/problems": [] }));
  finished("b1", "succeeded");
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "built", lastGoodPdfUrl: "/api/v1/builds/b1/pdf" });
  const good = useBuild.getState().lastGoodAt;
  expect(good).toBeTruthy();

  const problem = { severity: "error", category: "undefined_control_sequence", file: "main.tex", line: 4, message: "x", raw_excerpt: "", detail: null };
  mockApi(baseRoutes({ "GET /builds/b2/log": text("log two"), "GET /builds/b2/problems": [problem] }));
  queued("b2");
  started("b2");
  finished("b2", "failed", { error_count: 1, failure_code: "latex_errors", duration_ms: 2400 });
  await vi.advanceTimersByTimeAsync(0);
  const s = useBuild.getState();
  expect(s).toMatchObject({ state: "failed", lastGoodPdfUrl: "/api/v1/builds/b1/pdf", lastGoodAt: good, log: "log two" });
  expect(s.finished).toMatchObject({ errors: 1, durationMs: 2400 });
  expect(s.problems).toEqual([problem]);
});

test("build store: cancelled returns to the previous state", async () => {
  await enter();
  mockApi(baseRoutes({ "GET /builds/b1/log": text(""), "GET /builds/b1/problems": [] }));
  queued("b1");
  finished("b1", "succeeded", { warning_count: 2 });
  await vi.advanceTimersByTimeAsync(0);
  const built = useBuild.getState().finished;
  queued("b2");
  started("b2");
  expect(useBuild.getState().state).toBe("building");
  finished("b2", "cancelled");
  expect(useBuild.getState()).toMatchObject({ state: "built", finished: built, pass: null });

  // A replaced build keeps the state from before the first of them.
  queued("b3");
  queued("b4");
  finished("b3", "cancelled");
  finished("b4", "cancelled");
  expect(useBuild.getState()).toMatchObject({ state: "built", finished: built });
});

test("build store: reopening a project loads its latest build, and a reconnect loads it again", async () => {
  const row = (id: string, status: string, over: object = {}) => ({
    id, project_id: "p1", root: "main.tex", engine: "pdflatex", status, failure_code: null, exit_code: 0,
    created_at: "2026-11-08T14:00:00+00:00", started_at: "2026-11-08T14:00:01+00:00", finished_at: "2026-11-08T14:00:04+00:00",
    error_count: 0, warning_count: 0, has_pdf: status.startsWith("succeeded"), root_id: "r1", profile_id: "pr1", ...over,
  });
  await enter({
    "GET /projects/p1/builds?limit=20": [row("b3", "cancelled"), row("b2", "failed", { error_count: 2, has_pdf: false }), row("b1", "succeeded")],
    "GET /builds/b2/log": text("l"),
    "GET /builds/b2/problems": [],
  });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "failed", buildId: "b2", lastGoodPdfUrl: "/api/v1/builds/b1/pdf" });
  expect(useBuild.getState().finished).toMatchObject({ errors: 2, durationMs: 3000 });

  mockApi(baseRoutes({ "GET /projects/p1/builds?limit=20": [row("b5", "running", { finished_at: null })] }));
  useConnection.setState({ state: "reconnecting" });
  useConnection.setState({ state: "connected" });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "building", buildId: "b5" });
});

test("build store: a reconnect during a build keeps the streamed log and the start time", async () => {
  await enter();
  queued("b1");
  started("b1");
  emit("build.pass", { build_id: "b1", tool: "pdflatex", pass: 2 });
  emit("build.output", { build_id: "b1", chunk: "streamed " });
  const row = {
    id: "b1", project_id: "p1", root: "main.tex", engine: "pdflatex", status: "running", failure_code: null, exit_code: null,
    created_at: "2026-11-08T14:00:00+00:00", started_at: "2026-11-08T14:00:01+00:00", finished_at: null,
    error_count: 0, warning_count: 0, has_pdf: false, root_id: "r1", profile_id: "pr1",
  };
  mockApi(baseRoutes({ "GET /projects/p1/builds?limit=20": [row] }));
  useConnection.setState({ state: "reconnecting" });
  useConnection.setState({ state: "connected" });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({
    state: "building", buildId: "b1", log: "streamed ", pass: { tool: "pdflatex", n: 2 }, startedAt: Date.parse(row.started_at),
  });
});

test("build store: stopping a build brings back the previous build's log and problems", async () => {
  await enter();
  const problem = { severity: "warning", category: "overfull_box", file: "main.tex", line: 9, message: "w", raw_excerpt: "", detail: null };
  mockApi(baseRoutes({ "GET /builds/b1/log": text("log of b1"), "GET /builds/b1/problems": [problem] }));
  queued("b1");
  finished("b1", "succeeded", { warning_count: 1 });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ log: "log of b1", problems: [problem] });
  queued("b2");
  expect(useBuild.getState()).toMatchObject({ log: "", problems: [] });
  finished("b2", "cancelled");
  expect(useBuild.getState()).toMatchObject({ state: "built", log: "log of b1", problems: [problem] });
});

test("build store: compile waiting for a decision says which file and shows its tab, open or closed", async () => {
  const tab = (path: string, over: Record<string, unknown> = {}) => ({
    id: newTabId(), path, text: "x\n", baseHash: "h", encoding: "utf-8", eol: "lf" as const, unsaved: true, diskChanged: false,
    state: "normal" as const, cursor: { line: 1, column: 1 }, scrollTop: 0, ...over,
  });
  const api = await enter({ "POST /projects/p1/builds": { build_id: "b1" } });
  useEditor.getState().enter("p1");
  useEditor.setState({ tabs: [tab("main.tex", { unsaved: false }), tab("ch/results.tex", { state: "conflict" })], active: "main.tex" });
  await useBuild.getState().compile();
  expect(api.keys()).not.toContain("POST /projects/p1/builds");
  expect(useBuild.getState().notice).toBe("Compile is waiting: results.tex needs a decision first.");
  expect(useEditor.getState().active).toBe("ch/results.tex");

  // A closed tab whose file was deleted: it reopens in its view.
  useEditor.setState({ tabs: [tab("main.tex", { unsaved: false }), tab("gone.tex", { state: "deleted" })], active: "main.tex" });
  useEditor.getState().close("gone.tex");
  mockApi(baseRoutes({ "POST /projects/p1/builds": { build_id: "b1" } })); // GET gone.tex answers 404
  await useBuild.getState().compile();
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState().notice).toBe("Compile is waiting: gone.tex needs a decision first.");
  expect(useEditor.getState().active).toBe("gone.tex");
  expect(useEditor.getState().tabs.find((t) => t.path === "gone.tex")?.state).toBe("deleted");
});

// Spec 3.1 "Switching": two main files, thesis.tex (Final, Draft) and slides.tex (Default).
const final = profile({ id: "pF", name: "Final" });
const draft = profile({ id: "pD", name: "Draft" });
const slidesDefault = profile({ id: "pS", name: "Default" });
const twoMains = (rootId: string, profileId: string) =>
  project({
    main_files: [
      mainFile({ id: "rT", rel_path: "thesis.tex", profile_id: "pF", profiles: [final, draft] }),
      mainFile({ id: "rS", rel_path: "slides.tex", profile_id: "pS", profiles: [slidesDefault] }),
    ],
    selected: { root_id: rootId, profile_id: profileId },
  });
const select = (rootId: string, profileId: string) => useProjects.setState({ projects: [twoMains(rootId, profileId)] });
const buildRow = (id: string, status: string, root_id: string | null, profile_id: string | null, over: object = {}) => ({
  id, project_id: "p1", root: "x.tex", engine: "pdflatex", status, failure_code: null, exit_code: 0,
  created_at: "2026-11-08T14:00:00+00:00", started_at: "2026-11-08T14:00:01+00:00", finished_at: "2026-11-08T14:00:04+00:00",
  error_count: 0, warning_count: 0, has_pdf: false, root_id, profile_id, profile_name: null, job_name: "x", ...over,
});

test("build store: the selected main file and profile's builds are shown; a trimmed preview shows no PDF", async () => {
  select("rS", "pS");
  await enter({
    "GET /projects/p1/builds?limit=20": [
      buildRow("b3", "succeeded", "rT", "pF", { has_pdf: true }),
      buildRow("b2", "failed", "rS", "pS", { error_count: 1 }),
      buildRow("b1", "succeeded", "rS", "pS"), // its preview was trimmed when b3 kept the project's one preview
      buildRow("b0", "succeeded", null, null, { has_pdf: true }), // from before profiles: matches no selection
    ],
    "GET /builds/b2/log": text("slides log"),
    "GET /builds/b2/problems": [],
    "GET /builds/b3/log": text("thesis log"),
    "GET /builds/b3/problems": [],
  });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "failed", buildId: "b2", lastGoodPdfUrl: null, log: "slides log" });
  expect(useBuild.getState().pair).toEqual({ rootId: "rS", profileId: "pS" });

  select("rT", "pF");
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "built", buildId: "b3", lastGoodPdfUrl: "/api/v1/builds/b3/pdf", log: "thesis log" });

  // A profile never built shows nothing, even though the project has builds.
  select("rT", "pD");
  expect(useBuild.getState()).toMatchObject({ state: "never", buildId: null, lastGoodPdfUrl: null, log: "", problems: [], projectBuilt: true });

  // Only builds from before profiles: nothing matches.
  select("rS", "pS");
  mockApi(baseRoutes({ "GET /projects/p1/builds?limit=20": [buildRow("b0", "succeeded", null, null, { has_pdf: true })] }));
  await useBuild.getState().enter("p1");
  expect(useBuild.getState()).toMatchObject({ state: "never", lastGoodPdfUrl: null });
});

test("build store: a build of another main file or profile doesn't replace the one shown", async () => {
  select("rS", "pS");
  await enter({
    "GET /projects/p1/builds?limit=20": [buildRow("b1", "succeeded", "rS", "pS", { has_pdf: true })],
    "GET /builds/b1/log": text("slides log"),
    "GET /builds/b1/problems": [],
    "GET /builds/b2": buildRow("b2", "running", "rT", "pF"),
    "GET /builds/b2/log": text("thesis log"),
    "GET /builds/b2/problems": [],
  });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "built", buildId: "b1", lastGoodPdfUrl: "/api/v1/builds/b1/pdf" });

  // An agent builds thesis.tex (Final): once the window knows whose build it is, slides.tex's stays shown.
  queued("b2");
  started("b2");
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "built", buildId: "b1", log: "slides log" });
  emit("build.output", { build_id: "b2", chunk: "thesis output" });
  expect(useBuild.getState().log).toBe("slides log");
  finished("b2", "succeeded");
  await vi.advanceTimersByTimeAsync(0);
  // Only one preview is kept per project: slides.tex's went when thesis.tex's arrived.
  expect(useBuild.getState()).toMatchObject({ state: "built", buildId: "b1", log: "slides log", lastGoodPdfUrl: null });

  select("rT", "pF");
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "built", buildId: "b2", lastGoodPdfUrl: "/api/v1/builds/b2/pdf", log: "thesis log" });
});

test("build store: Compile builds the selected profile, and its build shows at once", async () => {
  select("rT", "pD");
  const api = await enter({ "POST /projects/p1/builds": { build_id: "b7" } });
  await useBuild.getState().compile();
  expect(api.calls.find((c) => c.key === "POST /projects/p1/builds")?.body).toEqual({ profile_id: "pD" });
  queued("b7");
  await vi.advanceTimersByTimeAsync(0);
  expect(api.keys()).not.toContain("GET /builds/b7");
  expect(useBuild.getState()).toMatchObject({ state: "building", buildId: "b7", pair: { rootId: "rT", profileId: "pD" } });

  // A build of another profile, here an agent's Problems action: that profile is posted.
  await useBuild.getState().compile("pF");
  expect(api.calls.filter((c) => c.key === "POST /projects/p1/builds").at(-1)?.body).toEqual({ profile_id: "pF" });
});

test("build store: a running build stays the project's after switching away: Stop cancels it and Clean refuses", async () => {
  select("rT", "pF");
  const api = await enter({ "GET /builds/b5": buildRow("b5", "running", "rT", "pF"), "POST /builds/b5/cancel": undefined });
  queued("b5");
  emit("build.pass", { build_id: "b5", tool: "pdflatex", pass: 1 });
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "building", running: { buildId: "b5", pair: { rootId: "rT", profileId: "pF" } } });

  select("rS", "pS");
  expect(useBuild.getState()).toMatchObject({ state: "never", running: { buildId: "b5", pass: { tool: "pdflatex", n: 1 } } });
  await useBuild.getState().stop();
  expect(api.keys()).toContain("POST /builds/b5/cancel");
  await expect(useBuild.getState().clean()).rejects.toThrow("Stop the build first, then clean.");

  finished("b5", "cancelled");
  expect(useBuild.getState().running).toBeNull();
});

test("build store: a reload while a build's problems are on their way keeps them", async () => {
  const problem = { severity: "error", category: "latex_error", file: "s.tex", line: 2, message: "x", raw_excerpt: "", detail: null };
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => (release = r));
  let asked = 0;
  select("rS", "pS");
  await enter({
    "GET /projects/p1/builds?limit=20": [buildRow("b2", "failed", "rS", "pS", { error_count: 1 })],
    "GET /builds/b2/log": text("slides log"),
    "GET /builds/b2/problems": async () => {
      asked++;
      await gate;
      return [problem];
    },
  });
  await vi.advanceTimersByTimeAsync(0);
  expect(asked).toBe(1);
  // A reconnect reloads the builds while the first answer is still on its way.
  useConnection.setState({ state: "reconnecting" });
  useConnection.setState({ state: "connected" });
  await vi.advanceTimersByTimeAsync(0);
  release();
  await vi.advanceTimersByTimeAsync(0);
  expect(useBuild.getState()).toMatchObject({ state: "failed", buildId: "b2", problems: [problem], log: "slides log" });
  expect(asked).toBe(1);
});
