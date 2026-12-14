import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act } from "@testing-library/react";
import { mockApi } from "../test/mockApi";
import { useConnection } from "./connection";
import { useAppNotices } from "./appNotices";
import { useEditor } from "./editor";
import { useProjects } from "./projects";
import { project } from "../test/fixtures";

const tex = { tools: {}, package_db_ok: true, ready: true, auto_install: "never" };

beforeEach(() => {
  useProjects.setState({ projects: [], loaded: false, tex: null, texChecking: false, texError: null, drafts: {}, lastBuild: {}, current: null });
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("projects store: load reads projects, draft counts and the newest build", async () => {
  mockApi({
    "GET /projects": [project(), project({ id: "p2", missing: true })],
    "GET /drafts": [
      { project_id: "p2", path: "a.tex" },
      { project_id: "p2", path: "b.tex" },
    ],
    "GET /projects/p1/builds?limit=1": [{ status: "failed", created_at: "x", finished_at: "y" }],
  });
  await useProjects.getState().load();
  const s = useProjects.getState();
  expect(s.projects.map((p) => p.id)).toEqual(["p1", "p2"]);
  expect(s.drafts).toEqual({ p2: 2 });
  expect(s.lastBuild.p1?.status).toBe("failed");
  expect(s.lastBuild.p2).toBeUndefined();
});

test("projects store: openInWindow(false) posts /projects/open and sets current; true opens a window", async () => {
  const api = mockApi({ "POST /projects/open": project() });
  useProjects.setState({ projects: [project()] });
  await useProjects.getState().openInWindow("p1", false);
  expect(api.calls[0]).toEqual({ key: "POST /projects/open", body: { path: "C:\\Users\\a\\LaTeX\\thesis" } });
  expect(useProjects.getState().current).toBe("p1");

  const open = vi.spyOn(window, "open").mockReturnValue(null);
  await useProjects.getState().openInWindow("p1", true);
  expect(open).toHaveBeenCalledWith("/?project=p1", "_blank");
});

test("projects store: switching to a project in this window runs the drafts check and restores its drafts", async () => {
  const notes = project({ id: "p2", path: "C:\\Users\\a\\LaTeX\\notes" });
  const api = mockApi({
    "POST /projects/open": notes,
    "GET /session": { session: null },
    "POST /projects/p2/drafts/check": [
      { path: "a.tex", action: "restore", content: "A mine\n", base_hash: "ha", disk_hash: "ha", encoding: "utf-8", eol: "lf", saved_at: "2026-11-08T14:09:00Z" },
    ],
  });
  useProjects.setState({ projects: [project(), notes], current: "p1" });
  await useProjects.getState().openInWindow("p2", false);
  expect(api.keys()).toContain("POST /projects/p2/drafts/check");
  expect(useProjects.getState().current).toBe("p2");
  expect(useEditor.getState().tabs).toMatchObject([{ path: "a.tex", text: "A mine\n", unsaved: true, state: "normal" }]);
  useEditor.getState().leave();
});

test("projects store: a failed TeX check records its message and a later success clears it", async () => {
  mockApi({ "GET /tex/status": () => new Response(JSON.stringify({ code: "boom", message: "Network error" }), { status: 500 }) });
  await expect(useProjects.getState().loadTex()).rejects.toThrow("Network error");
  expect(useProjects.getState().texError).toBe("Network error");
  expect(useProjects.getState().texChecking).toBe(false);

  mockApi({ "GET /tex/status?refresh=true": tex });
  await useProjects.getState().recheckTex();
  expect(useProjects.getState().texError).toBeNull();
});

test("projects store: pin patches the project", async () => {
  const api = mockApi({ "PATCH /projects/p1": project({ pinned: true }) });
  useProjects.setState({ projects: [project()] });
  await useProjects.getState().pin("p1", true);
  expect(api.calls[0].body).toEqual({ pinned: true });
  expect(useProjects.getState().projects[0].pinned).toBe(true);
});

test("projects store: reloads the list and TeX status when the connection comes back", async () => {
  const api = mockApi({ "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": tex, "GET /projects/p1/builds?limit=1": [] });
  await useProjects.getState().load();
  api.calls.length = 0;

  await act(async () => {
    useConnection.setState({ state: "reconnecting" });
  });
  expect(api.calls).toHaveLength(0);
  await act(async () => {
    useConnection.setState({ state: "connected" });
  });
  await vi.waitFor(() => expect(api.keys()).toEqual(expect.arrayContaining(["GET /projects", "GET /tex/status"])));
});

test("projects store: a reconnect re-watches the open project by id and never posts /projects/open", async () => {
  const api = mockApi({ "POST /projects/p1/watch": undefined, "GET /projects": [project()], "GET /drafts": [], "GET /tex/status": tex });
  useProjects.setState({ projects: [project(), project({ id: "p2", path: "C:\\Users\\a\\LaTeX\\notes" })], current: "p1", loaded: true });
  await act(async () => {
    useConnection.setState({ state: "reconnecting" });
  });
  expect(api.keys()).not.toContain("POST /projects/p1/watch");
  await act(async () => {
    useConnection.setState({ state: "connected" });
  });
  await vi.waitFor(() => expect(api.keys()).toContain("POST /projects/p1/watch"));
  expect(api.keys()).not.toContain("POST /projects/open");

  // On the project list, nothing is opened.
  api.calls.length = 0;
  useProjects.setState({ current: null });
  await act(async () => {
    useConnection.setState({ state: "down" });
  });
  await act(async () => {
    useConnection.setState({ state: "connected" });
  });
  await vi.waitFor(() => expect(api.keys()).toContain("GET /projects"));
  expect(api.keys()).not.toContain("POST /projects/open");
});

test("projects store: a reconnect that finds the open project gone leaves it with the removed banner", async () => {
  mockApi({
    "POST /projects/p1/watch": new Response(JSON.stringify({ code: "not_found", message: "No such project" }), { status: 404 }),
    "GET /projects": [],
    "GET /drafts": [],
    "GET /tex/status": tex,
  });
  useProjects.setState({ projects: [project()], current: "p1", loaded: true });
  await act(async () => {
    useConnection.setState({ state: "reconnecting" });
  });
  await act(async () => {
    useConnection.setState({ state: "connected" });
  });
  await vi.waitFor(() => expect(useProjects.getState().current).toBeNull());
  expect(useAppNotices.getState().gone).toBe("This project was removed from the list in another window.");
});
