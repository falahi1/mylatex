import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";
import { events } from "./api/events";
import { useAppNotices } from "./stores/appNotices";
import { useConnection } from "./stores/connection";
import { useEditor } from "./stores/editor";
import { newTabId } from "./stores/editorShared";
import { mockApi } from "./test/mockApi";

import { project, readyTex, settingsBody } from "./test/fixtures";
import { editorRoutes } from "./test/editor";
import { mockUploads } from "./test/upload";
import { useProjects } from "./stores/projects";

beforeEach(() => {
  mockApi({ "GET /projects": [], "GET /drafts": [], "GET /tex/status": readyTex });
});
afterEach(() => vi.unstubAllGlobals());

test("renders the app root", () => {
  render(<App />);
  expect(screen.getByRole("main")).toBeInTheDocument();
});

test("app shows the down bar and asks before closing only while down", () => {
  render(<App />);
  expect(screen.queryByText(/Lost contact with the app/)).not.toBeInTheDocument();
  const calm = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(calm);
  expect(calm.defaultPrevented).toBe(false);

  act(() => useConnection.setState({ state: "down" }));
  const bar = screen.getByRole("alert");
  expect(bar).toHaveTextContent(
    "Lost contact with the app. Your edits are still in this window, so don't close it. Saving and compiling are paused. Start MyLaTeX again by running `mylatex` in your project folder; this window reconnects by itself.",
  );
  expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
  const down = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(down);
  expect(down.defaultPrevented).toBe(true);

  act(() => useConnection.setState({ state: "connected" }));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  const after = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(after);
  expect(after.defaultPrevented).toBe(false);
});

test("window title follows the project", async () => {
  mockApi({ ...editorRoutes(), "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [project()], current: null, loaded: true });
  render(<App />);
  expect(document.title).toBe("MyLaTeX");
  act(() => useProjects.setState({ current: "p1" }));
  expect(document.title).toBe("thesis · MyLaTeX");
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  act(() => useProjects.getState().closeProject());
  expect(document.title).toBe("MyLaTeX");
});

test("a project that goes missing sends the window back to the project list", async () => {
  mockApi({ ...editorRoutes(), "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [project()], current: "p1", loaded: true });
  render(<App />);
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  act(() => useProjects.setState({ projects: [project({ missing: true })] }));
  expect(await screen.findByRole("table", { name: "Projects" })).toBeInTheDocument();
  expect(useProjects.getState().current).toBeNull();
});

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

/** Connects the event socket and answers a function that delivers one event to it. */
function liveEvents() {
  MockSocket.instances = [];
  vi.stubGlobal("WebSocket", MockSocket);
  events.connect();
  const socket = MockSocket.instances[0];
  act(() => socket.onopen!());
  return (e: Record<string, unknown>) => act(() => socket.onmessage!({ data: JSON.stringify({ ts: "t", seq: 1, ...e }) }));
}

test("projects.changed: the open project removed in another window sends this one back to the list with a banner", async () => {
  const api = mockApi({
    ...editorRoutes(),
    "GET /projects": [project({ id: "p2", name: "notes" })],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "PUT /projects/p1/draft": undefined,
  });
  useProjects.setState({ projects: [project(), project({ id: "p2", name: "notes" })], current: "p1", loaded: true });
  useAppNotices.setState({ gone: null });
  render(<App />);
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  const send = liveEvents();
  try {
    await act(async () => {
      useEditor.setState({
        tabs: [{ id: newTabId(), path: "main.tex", text: "mine", baseHash: "h", encoding: "utf-8", eol: "lf", unsaved: true, diskChanged: false, state: "normal", cursor: { line: 1, column: 1 }, scrollTop: 0 }],
        active: "main.tex",
      });
      useEditor.getState().setText("main.tex", "mine, edited");
    });
    send({ type: "projects.changed", project_id: "p1", kind: "removed" });
    expect(await screen.findByRole("table", { name: "Projects" })).toBeInTheDocument();
    expect(screen.getByText("This project was removed from the list in another window.")).toBeInTheDocument();
    expect(useProjects.getState().current).toBeNull();
    // The draft went before the window left, and the list was read again.
    const keys = api.keys();
    expect(keys).toContain("PUT /projects/p1/draft");
    expect(keys).toContain("GET /projects");
  } finally {
    events.disconnect();
  }
});

test("projects.changed: deleted says so; another project's change only reloads the list", async () => {
  const api = mockApi({ ...editorRoutes(), "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [project(), project({ id: "p2", name: "notes" })], current: "p1", loaded: true });
  useAppNotices.setState({ gone: null });
  render(<App />);
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  const send = liveEvents();
  try {
    send({ type: "projects.changed", project_id: "p2", kind: "deleted" });
    await vi.waitFor(() => expect(api.keys()).toContain("GET /projects"));
    expect(useProjects.getState().current).toBe("p1");
    send({ type: "projects.changed", project_id: "p1", kind: "deleted" });
    expect(await screen.findByText("This project was deleted in another window.")).toBeInTheDocument();
    expect(useProjects.getState().current).toBeNull();
  } finally {
    events.disconnect();
  }
});

test("projects.changed: the open project renamed in another window shows its new name in the top bar", async () => {
  const renamed = project({ name: "thesis-final", path: "C:\\Users\\a\\LaTeX\\thesis-final" });
  mockApi({ ...editorRoutes(), "GET /projects": [renamed], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [project()], current: "p1", loaded: true });
  render(<App />);
  expect(await screen.findByRole("region", { name: "Editor" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Project: thesis" })).toBeInTheDocument();
  const send = liveEvents();
  try {
    send({ type: "projects.changed", project_id: "p1", kind: "renamed" });
    expect(await screen.findByRole("button", { name: "Project: thesis-final" })).toBeInTheDocument();
    expect(useProjects.getState().projects[0].path).toBe("C:\\Users\\a\\LaTeX\\thesis-final");
    expect(useProjects.getState().current).toBe("p1");
  } finally {
    events.disconnect();
  }
});

test("files dragged from Explorer outside the file tree are refused, so the browser doesn't open them", async () => {
  mockApi({ ...editorRoutes(), "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [project()], current: "p1", loaded: true });
  render(<App />);
  const pdf = await screen.findByRole("region", { name: "PDF preview" });
  const over = { files: [], types: ["Files"], dropEffect: "copy" };
  expect(fireEvent.dragOver(pdf, { dataTransfer: over })).toBe(false);
  expect(over.dropEffect).toBe("none");
  expect(fireEvent.drop(pdf, { dataTransfer: { files: [new File(["x"], "a.pdf")], types: ["Files"] } })).toBe(false);
  // Dragging anything else (text, a link) is left alone.
  expect(fireEvent.drop(pdf, { dataTransfer: { files: [], types: ["text/plain"] } })).toBe(true);
  // The tree still takes files.
  const tree = await screen.findByRole("tree", { name: "Project files" });
  const onTree = { files: [], types: ["Files"], dropEffect: "none" };
  fireEvent.dragOver(tree, { dataTransfer: onTree });
  expect(onTree.dropEffect).toBe("copy");
});

test("the start-up notices are read again when the connection comes back (a new backend start)", async () => {
  let notices: unknown[] = [];
  mockApi({
    "GET /projects": [],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "GET /app/status": () => ({ previous_exit: "clean", notices, data_dir: "d", version: "0.1.0", ui_build: null }),
  });
  useProjects.setState({ projects: [], current: null, loaded: true });
  useAppNotices.setState({ notices: [], dismissed: [], gone: null });
  render(<App />);
  await screen.findByRole("heading", { name: "No projects yet" });
  expect(screen.queryByText(/restored from a backup/)).not.toBeInTheDocument();
  notices = [{ code: "database_restored", message: "m", detail: null }];
  await act(async () => useConnection.setState({ state: "down" }));
  await act(async () => useConnection.setState({ state: "connected" }));
  expect(await screen.findByText(/restored from a backup/)).toBeInTheDocument();
});

const draft = { project_id: "p1", project_name: "thesis", project_path: "C:/LaTeX/thesis", known: true, path: "a.tex", saved_at: "2026-01-02T10:00:00Z" };
const kept = { path: "a.tex", action: "restore", content: "x", base_hash: "h", disk_hash: "h", encoding: "utf-8", eol: "lf", saved_at: "2026-01-02T10:00:00Z" };

/** The list with one draft of p1; Discard in Unsaved work deletes it. */
function draftRoutes() {
  let left = [draft];
  return {
    "GET /projects": [project()],
    "GET /drafts": () => left,
    "GET /tex/status": readyTex,
    "GET /projects/p1/builds?limit=1": [],
    "POST /projects/p1/drafts/check": () => left.map(() => kept),
    "DELETE /drafts/p1?path=a.tex": () => {
      left = [];
    },
  };
}

test("focus: Unsaved work takes the focus on its heading, and Back returns it to the Unsaved work button", async () => {
  const user = userEvent.setup();
  mockApi(draftRoutes());
  useProjects.setState({ projects: [project()], current: null, loaded: true, drafts: { p1: 1 } });
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Unsaved work/ }));
  expect(await screen.findByRole("heading", { level: 1, name: /Unsaved work/ })).toHaveFocus();
  await screen.findByText("a.tex");
  await user.click(screen.getByRole("button", { name: "Back" }));
  expect(await screen.findByRole("button", { name: /Unsaved work/ })).toHaveFocus();
});

test("focus: back from Unsaved work with no drafts left, the list's heading has the focus", async () => {
  const user = userEvent.setup();
  mockApi(draftRoutes());
  useProjects.setState({ projects: [project()], current: null, loaded: true, drafts: { p1: 1 } });
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Unsaved work/ }));
  await user.click(await screen.findByRole("button", { name: "Discard…" }));
  await user.click(await screen.findByRole("button", { name: "Discard draft" }));
  await screen.findByText(/Nothing unsaved/);
  await waitFor(() => expect(useProjects.getState().drafts).toEqual({}));
  await user.keyboard("{Escape}");
  expect(await screen.findByRole("heading", { level: 1, name: "MyLaTeX" })).toHaveFocus();
});

test("focus: Settings from the list takes the focus on its heading, and Esc returns it to the Settings button", async () => {
  const user = userEvent.setup();
  mockApi({ "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex, "GET /settings": settingsBody(), "GET /projects/p1/builds?limit=1": [] });
  useProjects.setState({ projects: [project()], current: null, loaded: true, drafts: {} });
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(await screen.findByRole("button", { name: "Settings" })).toHaveFocus();
});

test("focus: Settings from the editor returns the focus to the editor's Settings button", async () => {
  const user = userEvent.setup();
  mockApi({ ...editorRoutes(), "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": readyTex, "GET /settings": settingsBody() });
  useProjects.setState({ projects: [project()], current: "p1", loaded: true });
  render(<App />);
  await screen.findByRole("region", { name: "Editor" });
  await user.click(screen.getByRole("button", { name: "Settings" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toHaveFocus();
  await user.click(screen.getByRole("button", { name: "Back" }));
  expect(await screen.findByRole("button", { name: "Settings" })).toHaveFocus();
});

test("Import ZIP… opens the dialog for the chosen file, and the imported project opens in this window", async () => {
  const user = userEvent.setup();
  const made = project({ id: "z1", name: "paper", trust: "restricted" });
  useProjects.setState({ projects: [], current: null });
  mockApi({
    "GET /session": { session: null },
    "GET /projects": [],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "GET /projects/z1": made,
    "POST /projects/open": made,
    "POST /projects/z1/drafts/check": [],
  });
  const sent = mockUploads();
  render(<App />);
  await user.upload(await screen.findByLabelText("Choose a ZIP to import"), new File(["PK"], "paper.zip"));
  const location = within(screen.getByRole("dialog", { name: "Import ZIP" })).getByLabelText("Location");
  await user.clear(location);
  await user.type(location, "D:/Work");
  await user.click(screen.getByRole("button", { name: "Import" }));
  await sent[0].answer(201, { project: made, guessed_name: null });
  await waitFor(() => expect(useProjects.getState().current).toBe("z1"));
  expect(screen.queryByRole("dialog", { name: "Import ZIP" })).not.toBeInTheDocument();
});
