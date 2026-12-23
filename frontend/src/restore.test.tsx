import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import App from "./App";
import { events } from "./api/events";
import type { Session, WindowState } from "./api/types";
import { enterProject, useRestore } from "./restore";
import { useConnection } from "./stores/connection";
import { useEditor } from "./stores/editor";
import { useProjects } from "./stores/projects";
import { useSession } from "./stores/session";
import { editorRoutes } from "./test/editor";
import { project, readyTex, treeFixture } from "./test/fixtures";
import { mockApi } from "./test/mockApi";
import { fakeEvents } from "./test/socket";

const file = (path: string, content: string, hash: string) => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });
const check = (path: string, action: string, content: string, base_hash: string | null, disk_hash: string | null) => ({
  path,
  action,
  content,
  base_hash,
  disk_hash,
  encoding: "utf-8",
  eol: "lf",
  saved_at: todayAt1409(),
});

/** Today, so the header shows the time alone. */
function todayAt1409(): string {
  const d = new Date();
  d.setHours(14, 9, 0, 0);
  return d.toISOString();
}
const win = (project_id: string, tabs: WindowState["tabs"] = [], active_tab: string | null = null): WindowState => ({
  project_id,
  tabs,
  active_tab,
  layout: null,
});
const notes = project({ id: "p2", name: "notes", path: "C:\\Users\\a\\LaTeX\\notes" });
const savedTab = { path: "a.tex", line: 2, column: 3, scroll_top: 0 };

function start(extra: Record<string, unknown> = {}, previousExit = "clean") {
  const api = mockApi({
    ...editorRoutes(),
    "GET /projects": [project(), notes],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "GET /app/status": { previous_exit: previousExit, notices: [], data_dir: "C:\\data" },
    "GET /projects/p1": project(),
    "POST /projects/open": project(),
    // A slow request of the test before can drop the connection for a moment: the reconnect watches the project again,
    // and "not found" would close it.
    "POST /projects/p1/watch": undefined,
    "GET /session": { session: { windows: [win("p1", [savedTab], "a.tex")] } },
    "POST /projects/p1/drafts/check": [],
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\nline two\n", "ha"),
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": undefined,
    ...extra,
  });
  render(<App />);
  return api;
}

const editorView = () => EditorView.findFromDOM(document.querySelector(`#editor-panel .cm-editor`) as HTMLElement)!;
const crashText = /didn't close properly/;

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useProjects.setState({ projects: [], current: null, loaded: false, tex: null });
  useSession.setState({ windows: [], loaded: false });
  useEditor.getState().leave();
  useRestore.setState({ ready: null, notice: null });
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});
afterEach(() => {
  // The page goes away: pending session writes go now, so no timer is left for the next test.
  window.dispatchEvent(new Event("pagehide"));
  vi.useRealTimers();
  // Unmount while fetch is still the mock: the editor's unmount requests (an agent window leaving) would otherwise
  // reach the real fetch, fail, and flip the connection in the next test, which re-reads every open file.
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

test("restore: restore action reopens the text as unsaved with a dot", async () => {
  const api = start({ "POST /projects/p1/drafts/check": [check("a.tex", "restore", "A mine\nline two\n", "ha", "ha")] });
  const tab = await screen.findByRole("tab", { name: /a\.tex/ });
  expect(within(tab).getByText("unsaved, draft kept")).toBeInTheDocument();
  expect(useEditor.getState().tabs[0]).toMatchObject({
    text: "A mine\nline two\n",
    baseHash: "ha",
    unsaved: true,
    state: "normal",
    cursor: { line: 2, column: 3 },
  });
  expect(api.calls.find((c) => c.key === "POST /projects/open")?.body).toEqual({ path: project().path });
  // The cursor comes back where it was: line 2, column 3.
  await waitFor(() => expect(editorView().state.selection.main.head).toBe("A mine\n".length + 2));
  // Restoring writes nothing, and a clean exit shows no notice.
  expect(api.keys().filter((k) => k.startsWith("PUT /projects") || k.startsWith("DELETE"))).toEqual([]);
  expect(screen.queryByText(crashText)).not.toBeInTheDocument();
});

test("restore: drop action deletes nothing and shows nothing", async () => {
  const api = start({ "POST /projects/p1/drafts/check": [check("a.tex", "drop", "A\nline two\n", "h0", "ha")] }, "unclean");
  const tab = await screen.findByRole("tab", { name: /a\.tex/ });
  await waitFor(() => expect(useRestore.getState().ready).toBe("p1"));
  expect(within(tab).queryByText("unsaved, draft kept")).not.toBeInTheDocument();
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A\nline two\n", baseHash: "ha", unsaved: false, state: "normal" });
  expect(api.keys().filter((k) => k.startsWith("DELETE"))).toEqual([]);
  // Nothing was restored, so even after a crash there is no notice.
  expect(screen.queryByText(crashText)).not.toBeInTheDocument();
});

test("restore: conflict opens the conflict view with draft and disk side by side", async () => {
  const api = start({ "POST /projects/p1/drafts/check": [check("a.tex", "conflict", "A mine\n", "h-old", "ha")] });
  expect(await screen.findByRole("heading", { name: "a.tex changed outside the app" })).toBeInTheDocument();
  expect(screen.getByText(/Your unsaved draft is from 14:09\./)).toBeInTheDocument();
  expect(within(screen.getByRole("tab", { name: /a\.tex/ })).getByText("needs a decision")).toBeInTheDocument();
  expect(screen.getByText("Your draft")).toBeInTheDocument();
  expect(screen.getByText("File on disk")).toBeInTheDocument();
  await waitFor(() => {
    const sides = [...document.querySelectorAll(".cm-mergeView .cm-editor")].map(
      (el) => EditorView.findFromDOM(el as HTMLElement)!.state.doc.toString(),
    );
    expect(sides).toEqual(["A mine\n", "A\nline two\n"]);
  });
  // Nothing is overwritten until a choice is made.
  expect(api.keys().filter((k) => k.startsWith("PUT /projects") || k.startsWith("DELETE"))).toEqual([]);
});

test("restore: file_deleted opens the deleted view; Recreate saves with base_hash null", async () => {
  const user = userEvent.setup();
  const api = start({
    "POST /projects/p1/drafts/check": [check("a.tex", "file_deleted", "A mine\n", "ha", null)],
    "PUT /projects/p1/file": { hash: "h-new", history_id: null },
  });
  expect(await screen.findByRole("heading", { name: "a.tex no longer exists" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Recreate the file" }));
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "PUT /projects/p1/file")?.body).toEqual({
      path: "a.tex",
      content: "A mine\n",
      base_hash: null,
      encoding: "utf-8",
      eol: "lf",
    }),
  );
  await waitFor(() => expect(screen.queryByRole("heading", { name: /no longer exists/ })).not.toBeInTheDocument());
  // The heading goes as soon as the tab is normal again; the save's answer comes after.
  await waitFor(() => expect(useEditor.getState().tabs[0]).toMatchObject({ baseHash: "h-new", unsaved: false, state: "normal" }));
});

test("restore: crash notice copy, dismissible, only after an abnormal exit with restored drafts", async () => {
  const user = userEvent.setup();
  start(
    {
      "POST /projects/p1/drafts/check": [
        check("a.tex", "restore", "A mine\n", "ha", "ha"),
        check("b.tex", "restore", "B mine\n", "hb", "hb"),
      ],
    },
    "unclean",
  );
  const text = await screen.findByText(crashText);
  const bar = text.closest("[role=status]") as HTMLElement;
  expect(bar).toHaveTextContent(
    "The app didn't close properly last time. Your unsaved work has been restored: 2 files, marked with a dot.",
  );
  // b.tex was not in the saved tabs; its draft still comes back as a tab.
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["a.tex", "b.tex"]);
  await user.click(within(bar).getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByText(crashText)).not.toBeInTheDocument();
});

test("restore: a window opened with ?project= opens that project, not the session's first window", async () => {
  window.history.replaceState(null, "", "/?project=p2");
  const api = start({
    "GET /session": { session: { windows: [win("p1", [savedTab], "a.tex"), win("p2", [{ ...savedTab, path: "n.tex" }], "n.tex")] } },
    "GET /projects/p2": notes,
    "POST /projects/open": (body: unknown) => ((body as { path: string }).path === notes.path ? notes : project()),
    "POST /projects/p2/drafts/check": [],
    "GET /projects/p2/file?path=n.tex": file("n.tex", "N\n", "hn"),
    "GET /projects/p2/tree": treeFixture,
    "GET /projects/p2/analysis/roots": [],
    "GET /projects/p2/settings": {},
  });
  expect(await screen.findByRole("tab", { name: /n\.tex/ })).toBeInTheDocument();
  expect(useProjects.getState().current).toBe("p2");
  expect(api.calls.filter((c) => c.key === "POST /projects/open").map((c) => c.body)).toEqual([{ path: notes.path }]);
  expect(api.keys()).not.toContain("POST /projects/p1/drafts/check");
});

const notesRoutes = {
  "GET /projects/p2": notes,
  "POST /projects/p2/drafts/check": [],
  "GET /projects/p2/tree": treeFixture,
  "GET /projects/p2/analysis/roots": [],
  "GET /projects/p2/settings": {},
};

test("?open= runs the open-folder flow and enters the project", async () => {
  window.history.replaceState(null, "", `/?open=${encodeURIComponent(notes.path)}`);
  const api = start({
    ...notesRoutes,
    "POST /projects/open": (body: unknown) => ((body as { path: string }).path === notes.path ? notes : project()),
  });
  await waitFor(() => expect(useProjects.getState().current).toBe("p2"));
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  // The flow's open (as from the paste-a-path box), then entering the project; the session's first window stays shut.
  expect(api.calls.filter((c) => c.key === "POST /projects/open").map((c) => c.body)).toEqual([
    { path: notes.path, confirm_no_tex: false },
    { path: notes.path },
  ]);
  expect(api.keys()).not.toContain("POST /dialog/folder");
  expect(api.keys()).not.toContain("POST /projects/p1/drafts/check");
});

test("?open= leaves the address once read, so a reload restores the window as usual", async () => {
  window.history.replaceState(null, "", `/?keep=1&open=${encodeURIComponent(notes.path)}#x`);
  start({
    ...notesRoutes,
    "POST /projects/open": notes,
  });
  await waitFor(() => expect(useProjects.getState().current).toBe("p2"));
  expect(new URLSearchParams(window.location.search).has("open")).toBe(false);
  expect(window.location.search).toBe("?keep=1");
  expect(window.location.hash).toBe("#x");
});

test('?open= with no .tex files shows the existing "This folder has no .tex files" choice', async () => {
  const empty = "C:\\Users\\a\\Downloads\\figures";
  window.history.replaceState(null, "", `/?open=${encodeURIComponent(empty)}`);
  const api = start({
    "POST /projects/open": () =>
      new Response(JSON.stringify({ code: "no_tex_files", message: "This folder has no .tex files", detail: { path: empty } }), {
        status: 409,
      }),
  });
  expect(await screen.findByRole("dialog", { name: "This folder has no .tex files" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open anyway" })).toBeInTheDocument();
  expect(useProjects.getState().current).toBeNull();
  expect(api.calls.filter((c) => c.key === "POST /projects/open").map((c) => c.body)).toEqual([
    { path: empty, confirm_no_tex: false },
  ]);
});

test("restore: damaged or missing session starts on the project list", async () => {
  const api = start({ "GET /session": { session: null } }); // the backend moves a damaged file aside and answers null
  expect(await screen.findByRole("table", { name: "Projects" })).toBeInTheDocument();
  expect(useProjects.getState().current).toBeNull();
  expect(api.keys()).not.toContain("POST /projects/open");
});

test("restore: a session whose project can't be opened starts on the project list", async () => {
  start({
    "POST /projects/open": () => new Response(JSON.stringify({ code: "not_found", message: "Folder not found" }), { status: 404 }),
  });
  expect(await screen.findByRole("table", { name: "Projects" })).toBeInTheDocument();
  expect(useProjects.getState().current).toBeNull();
});

test("restore: a failed drafts check opens the saved tabs unchecked, with Retry", async () => {
  const user = userEvent.setup();
  let checkOk = false;
  const api = start({
    "POST /projects/p1/drafts/check": () => new Response(JSON.stringify({ code: "io_error", message: "x" }), { status: 500 }),
    "GET /projects/p1/drafts": () =>
      checkOk ? [check("a.tex", "restore", "A mine\n", "ha", "ha")] : new Response("{}", { status: 500 }),
  });
  expect(await screen.findByText(/Couldn't check a\.tex for unsaved work/)).toBeInTheDocument();
  expect(useEditor.getState().tabs[0]).toMatchObject({ state: "unchecked", unsaved: false });
  checkOk = true;
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A mine\n", unsaved: true, state: "normal" }));
  expect(api.keys().filter((k) => k.startsWith("PUT /projects"))).toEqual([]);
});

test("restore: tabs, cursor and scroll go to the session only once the restore has finished", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let release!: (v: unknown) => void;
  const api = start({
    "POST /projects/p1/drafts/check": () => new Promise((r) => (release = r)),
    "GET /projects/p1/file?path=b.tex": file("b.tex", "B\n", "hb"),
  });
  const puts = () => api.calls.filter((c) => c.key === "PUT /session").map((c) => (c.body as Session).windows[0]);
  await screen.findByRole("region", { name: "Editor" });
  await act(() => vi.advanceTimersByTimeAsync(3000));
  // Before the restore has finished, writes keep the saved tab list.
  expect(puts().length).toBeGreaterThan(0);
  for (const w of puts()) expect(w.tabs).toEqual([savedTab]);

  await act(async () => release([]));
  await screen.findByRole("tab", { name: /a\.tex/ });
  await act(() => useEditor.getState().open("b.tex"));
  await act(() => vi.advanceTimersByTimeAsync(2100));
  expect(puts().at(-1)).toMatchObject({
    project_id: "p1",
    tabs: [savedTab, { path: "b.tex", line: 1, column: 1, scroll_top: 0 }],
    active_tab: "b.tex",
  });

  // Typing moves the cursor on every key, but the session is written at most once per 2 s.
  const before = puts().length;
  const since = Date.now(); // the fake clock also runs with the real one, so a slow machine takes longer here
  for (let i = 0; i < 20; i++) {
    act(() => editorView().dispatch({ changes: { from: editorView().state.doc.length, insert: "x" }, selection: { anchor: editorView().state.doc.length + 1 } }));
    await act(() => vi.advanceTimersByTimeAsync(100));
  }
  await act(() => vi.advanceTimersByTimeAsync(2100));
  expect(puts().length - before).toBeLessThanOrEqual(1 + Math.floor((Date.now() - since) / 2000));
  expect(puts().at(-1)?.tabs[1]).toEqual({ path: "b.tex", line: 2, column: 21, scroll_top: 0 });
});

test.each(["a.tex", "sub/a.tex"])("restore: a file that moves while the tabs come back is restored at its new path (its draft read as %s)", async (listed) => {
  const { emit } = fakeEvents();
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  let b = file("b.tex", "\\input{a}\n", "hb");
  start({
    "GET /session": { session: { windows: [win("p1", [savedTab, { ...savedTab, path: "b.tex" }], "a.tex")] } },
    "POST /projects/p1/drafts/check": [check(listed, "restore", "A draft\n", "ha", "ha")],
    "GET /projects/p1/file?path=sub/a.tex": file("sub/a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=b.tex": async () => {
      const read = b;
      await gate;
      return read;
    },
  });
  await waitFor(() => expect(useEditor.getState().projectId).toBe("p1"));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20)); // b.tex is being read
    emit("files.moved", { project_id: "p1", moves: [{ from: "a.tex", to: "sub/a.tex" }], edited: [{ path: "b.tex", hash: "hb2" }] });
    b = file("b.tex", "\\input{sub/a}\n", "hb2");
    release();
  });
  await waitFor(() => expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["sub/a.tex", "b.tex"]));
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A draft\n", unsaved: true, state: "normal", cursor: { line: 2, column: 3 } });
  expect(useEditor.getState().tabs[1]).toMatchObject({ text: "\\input{sub/a}\n", baseHash: "hb2" });
  expect(useEditor.getState().active).toBe("sub/a.tex");
  events.disconnect();
});

/** The window entered p1, went back to the list, and enters again; `meanwhile` changes the session the backend holds. */
async function enterAgain(meanwhile: (stored: WindowState[]) => WindowState[], wait: number, routes: Record<string, unknown> = {}) {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let stored = [win("p1", [savedTab], "a.tex")];
  const api = start({
    "GET /session": () => ({ session: { windows: stored } }),
    "PUT /session": (body: unknown) => {
      stored = (body as Session).windows;
    },
    "GET /projects/p1/file?path=b.tex": file("b.tex", "B\n", "hb"),
    "GET /projects/p1/file?path=sub/a.tex": file("sub/a.tex", "A\nline two\n", "ha"),
    ...routes,
  });
  await screen.findByRole("tab", { name: /a\.tex/ });
  await waitFor(() => expect(useRestore.getState().ready).toBe("p1"));
  await act(() => vi.advanceTimersByTimeAsync(4000)); // nothing waits to be written
  await act(() => useEditor.getState().open("b.tex"));
  await act(() => vi.advanceTimersByTimeAsync(wait));
  act(() => useProjects.getState().closeProject());
  await screen.findByRole("table", { name: "Projects" });
  stored = meanwhile(stored);
  await act(async () => void (await enterProject("p1")));
  return api;
}
const openTabs = () => useEditor.getState().tabs.map((t) => t.path);

test("restore: a file moved by another window while this one was on the project list comes back at its new path", async () => {
  await enterAgain((stored) => JSON.parse(JSON.stringify(stored).replaceAll('"a.tex"', '"sub/a.tex"')) as WindowState[], 4000);
  expect(openTabs()).toEqual(["sub/a.tex", "b.tex"]);
});

test("restore: a tab opened just before the project was left is there on entering it again", async () => {
  await enterAgain((stored) => stored, 0);
  expect(openTabs()).toEqual(["a.tex", "b.tex"]);
});

test("restore: when the session can't be read again, the tabs this window knows come back", async () => {
  let fail = false;
  const answer = () => (fail ? new Response("{}", { status: 500 }) : { session: { windows: [win("p1", [savedTab], "a.tex")] } });
  await enterAgain((stored) => ((fail = true), stored), 4000, { "GET /session": answer });
  expect(openTabs()).toEqual(["a.tex", "b.tex"]);
});
