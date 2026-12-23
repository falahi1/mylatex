import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { DraftCheck, DraftSummary } from "../../api/types";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useProjects } from "../../stores/projects";
import { project } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { ProjectList } from "../projects/ProjectList";
import { UnsavedWork } from "./UnsavedWork";

const noop = () => {};

const summary = (
  project_id: string,
  project_name: string,
  path: string,
  known = true,
  project_path = "C:\\LaTeX\\" + project_name,
): DraftSummary => ({ project_id, project_name, project_path, known, path, saved_at: "2026-01-02T10:00:00Z" });

const check = (path: string, action: DraftCheck["action"], content = "text"): DraftCheck => ({
  path,
  action,
  content,
  base_hash: "h",
  disk_hash: "h",
  encoding: "utf-8",
  eol: "lf",
  saved_at: "2026-01-02T10:00:00Z",
});

beforeEach(() => {
  useProjects.setState({ projects: [], loaded: true, tex: null, texChecking: false, texError: null, drafts: {}, lastBuild: {}, current: null });
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("unsaved work: grouped by project with the four status lines", async () => {
  const api = mockApi({
    "GET /projects": [project({ id: "a", name: "alpha" }), project({ id: "m", name: "gone", missing: true }), project({ id: "c", name: "changed" })],
    "GET /drafts": [
      summary("a", "alpha", "ok.tex"),
      summary("c", "changed", "edited.tex"),
      summary("m", "gone", "lost.tex"),
      summary("x", "removed", "orphan.tex", false, "D:\\old\\removed"),
    ],
    "POST /projects/a/drafts/check": [check("ok.tex", "restore")],
    "POST /projects/c/drafts/check": [check("edited.tex", "conflict")],
    "POST /projects/m/drafts/check": [check("lost.tex", "folder_missing")],
  });
  render(<UnsavedWork onBack={noop} />);

  expect(await screen.findByRole("heading", { name: "alpha" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "gone" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "removed" })).toBeInTheDocument();
  expect(screen.getByText("Restores when you open the project")).toBeInTheDocument();
  expect(screen.getByText("File changed since; you'll choose which to keep")).toBeInTheDocument();
  expect(screen.getByText("Kept until the folder is found")).toBeInTheDocument();
  expect(screen.getByText("Its project was removed from the list")).toBeInTheDocument();
  expect(api.keys()).not.toContain("POST /projects/x/drafts/check");
});

test("unsaved work: a failed check says so with Retry, not what would happen", async () => {
  const user = userEvent.setup();
  let up = false;
  mockApi({
    "GET /projects": [project({ id: "m", name: "gone" })],
    "GET /drafts": [summary("m", "gone", "lost.tex")],
    "POST /projects/m/drafts/check": () =>
      up ? [check("lost.tex", "folder_missing")] : new Response(JSON.stringify({ code: "internal", message: "Boom" }), { status: 500 }),
  });
  render(<UnsavedWork onBack={noop} />);
  const row = (await screen.findByText("lost.tex")).closest("li")!;
  expect(row).toHaveTextContent("Couldn't check this draft. Try again.");
  expect(row).not.toHaveTextContent("Restores when you open the project");
  expect(within(row).queryByRole("button", { name: "Open project" })).not.toBeInTheDocument();
  up = true;
  await user.click(within(row).getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Kept until the folder is found")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Locate folder…" })).toBeInTheDocument();
});

test("unsaved work: Discard asks, then deletes only that draft", async () => {
  const user = userEvent.setup();
  let left = [summary("a", "alpha", "one.tex"), summary("a", "alpha", "two.tex")];
  const api = mockApi({
    "GET /projects": [project({ id: "a", name: "alpha" })],
    "GET /drafts": () => left,
    "POST /projects/a/drafts/check": () => left.map((d) => check(d.path, "restore")),
    "DELETE /drafts/a?path=one.tex": () => {
      left = left.filter((d) => d.path !== "one.tex");
    },
    "GET /projects/a/builds?limit=1": [],
  });
  render(<UnsavedWork onBack={noop} />);
  const row = (await screen.findByText("one.tex")).closest("li")!;
  await user.click(within(row).getByRole("button", { name: "Discard…" }));

  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("one.tex");
  expect(api.keys().filter((k) => k.startsWith("DELETE"))).toEqual([]);
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  await user.click(within(dialog).getByRole("button", { name: "Discard draft" }));

  await waitFor(() => expect(screen.queryByText("one.tex")).not.toBeInTheDocument());
  expect(api.keys().filter((k) => k.startsWith("DELETE"))).toEqual(["DELETE /drafts/a?path=one.tex"]);
  expect(screen.getByText("two.tex")).toBeInTheDocument();
});

test("unsaved work: Copy text copies the draft", async () => {
  const user = userEvent.setup();
  mockApi({
    "GET /projects": [project({ id: "a", name: "alpha" })],
    "GET /drafts": [summary("a", "alpha", "one.tex")],
    "POST /projects/a/drafts/check": [check("one.tex", "restore")],
    "GET /drafts/a": [{ ...check("one.tex", "restore", "my unsaved words") }],
  });
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Copy text" }));
  expect(writeText).toHaveBeenCalledWith("my unsaved words");
});

test('unsaved work: orphan drafts offer "Open this folder", which registers the recorded folder and enters it with its drafts', async () => {
  const user = userEvent.setup();
  let adopted = false;
  const api = mockApi({
    "GET /projects": () => (adopted ? [project({ id: "x", name: "removed", path: "D:\\old\\removed" })] : []),
    "GET /drafts": () => [summary("x", "removed", "orphan.tex", adopted, "D:\\old\\removed")],
    "POST /projects/open": () => {
      adopted = true;
      return project({ id: "x", name: "removed", path: "D:\\old\\removed" });
    },
    "POST /projects/x/drafts/check": [check("orphan.tex", "restore", "kept words")],
    "GET /projects/x/builds?limit=1": [],
    "GET /session": { session: null },
  });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Open this folder" }));
  await waitFor(() => expect(api.keys()).toContain("POST /projects/open"));
  expect(api.calls.find((c) => c.key === "POST /projects/open")!.body).toEqual({ path: "D:\\old\\removed" });
  // Like Locate…: the project is this window's current one, and its draft came back through the restore check.
  await waitFor(() => expect(useProjects.getState().current).toBe("x"));
  const keys = api.keys();
  expect(keys.indexOf("POST /projects/open")).toBeLessThan(keys.indexOf("POST /projects/x/drafts/check"));
  await waitFor(() => expect(useEditor.getState().tabs.map((t) => [t.path, t.text])).toEqual([["orphan.tex", "kept words"]]));
  useEditor.getState().leave();
});

test("locate: after relinking a missing project, its drafts go through the restore check", async () => {
  const user = userEvent.setup();
  const moved = project({ id: "m", name: "gone", path: "D:\\moved\\gone" });
  const api = mockApi({
    "GET /projects": [project({ id: "m", name: "gone", missing: true })],
    "GET /drafts": [summary("m", "gone", "lost.tex")],
    "POST /projects/m/drafts/check": () => [check("lost.tex", api.keys().includes("POST /projects/m/relink") ? "restore" : "folder_missing", "kept words")],
    "POST /dialog/folder": { path: "D:\\moved\\gone" },
    "POST /projects/m/relink": moved,
    "GET /projects/m/builds?limit=1": [],
    "GET /projects/m": moved,
    "POST /projects/open": moved,
    "GET /session": { session: null },
  });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Locate folder…" }));
  const dialog = await screen.findByRole("dialog", { name: "Locate project" });
  await user.click(within(dialog).getByRole("button", { name: "Yes" }));

  // enterProject: open, check, tabs. The project is now this window's current one, with the draft back as a tab.
  await waitFor(() => expect(useProjects.getState().current).toBe("m"));
  const keys = api.keys();
  expect(keys.indexOf("POST /projects/m/relink")).toBeLessThan(keys.indexOf("POST /projects/open"));
  expect(api.calls.find((c) => c.key === "POST /projects/open")!.body).toEqual({ path: "D:\\moved\\gone" });
  expect(keys.indexOf("POST /projects/open")).toBeLessThan(keys.lastIndexOf("POST /projects/m/drafts/check"));
  await waitFor(() => expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["lost.tex"]));
  expect(useEditor.getState().tabs[0].text).toBe("kept words");
});

test("locate: a relinked project that fails to open shows an alert", async () => {
  const user = userEvent.setup();
  mockApi({
    "GET /projects": [project({ id: "m", name: "gone", missing: true })],
    "GET /drafts": [summary("m", "gone", "lost.tex")],
    "POST /projects/m/drafts/check": [check("lost.tex", "folder_missing")],
    "POST /dialog/folder": { path: "D:\\moved\\gone" },
    "POST /projects/m/relink": project({ id: "m", name: "gone", path: "D:\\moved\\gone" }),
    "GET /projects/m/builds?limit=1": [],
    "POST /projects/open": () => new Response(JSON.stringify({ code: "io_error", message: "disk says no" }), { status: 500 }),
  });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Locate folder…" }));
  await user.click(within(await screen.findByRole("dialog", { name: "Locate project" })).getByRole("button", { name: "Yes" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("The folder was found, but the project could not be opened.");
  expect(alert).toHaveTextContent("disk says no");
});

test("unsaved work: a draft the check dropped (same as its file) is not listed or counted", async () => {
  mockApi({
    "GET /projects": [project({ id: "a", name: "alpha" })],
    "GET /drafts": [summary("a", "alpha", "same.tex"), summary("a", "alpha", "real.tex")],
    "POST /projects/a/drafts/check": [check("same.tex", "drop"), check("real.tex", "restore")],
    "GET /projects/a/builds?limit=1": [],
  });
  render(<UnsavedWork onBack={noop} />);
  expect(await screen.findByText("real.tex")).toBeInTheDocument();
  expect(screen.queryByText("same.tex")).not.toBeInTheDocument();
  expect(screen.getAllByText("Restores when you open the project")).toHaveLength(1);
  expect(screen.getByRole("heading", { name: "Unsaved work (1)" })).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "Copy text" })).toHaveLength(1);
  await waitFor(() => expect(useProjects.getState().drafts).toEqual({ a: 1 }));
});

test("unsaved work: a missing-folder draft can be discarded after asking", async () => {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /projects": [project({ id: "m", name: "gone", missing: true })],
    "GET /drafts": [summary("m", "gone", "lost.tex")],
    "POST /projects/m/drafts/check": [check("lost.tex", "folder_missing")],
    "DELETE /drafts/m?path=lost.tex": undefined,
  });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Discard…" }));
  expect(api.keys().some((k) => k.startsWith("DELETE"))).toBe(false);
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Discard draft" }));
  await waitFor(() => expect(api.keys()).toContain("DELETE /drafts/m?path=lost.tex"));
});

test("unsaved work: an orphan draft can be copied and discarded", async () => {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /projects": [],
    "GET /drafts": [summary("x", "removed", "orphan.tex", false, "D:\\old\\removed")],
    "GET /drafts/x": [check("orphan.tex", "restore", "orphan words")],
    "DELETE /drafts/x?path=orphan.tex": undefined,
  });
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  render(<UnsavedWork onBack={noop} />);
  await user.click(await screen.findByRole("button", { name: "Copy text" }));
  expect(writeText).toHaveBeenCalledWith("orphan words");
  expect(await screen.findByText("Copied to the clipboard")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Discard…" }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Discard draft" }));
  await waitFor(() => expect(api.keys()).toContain("DELETE /drafts/x?path=orphan.tex"));
});

test("project list: Unsaved work count matches the drafts and hides at 0", async () => {
  const user = userEvent.setup();
  const onUnsaved = vi.fn();
  mockApi({
    "GET /projects": [project({ id: "a", name: "alpha" })],
    "GET /drafts": [summary("a", "alpha", "one.tex"), summary("a", "alpha", "two.tex"), summary("x", "removed", "o.tex", false)],
    "GET /projects/a/builds?limit=1": [],
  });
  const { unmount } = render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} onUnsavedWork={onUnsaved} />);
  const button = await screen.findByRole("button", { name: /Unsaved work/ });
  expect(button).toHaveTextContent("Unsaved work 3");
  await user.click(button);
  expect(onUnsaved).toHaveBeenCalled();
  unmount();

  mockApi({ "GET /projects": [project({ id: "a", name: "alpha" })], "GET /drafts": [], "GET /projects/a/builds?limit=1": [] });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} onUnsavedWork={onUnsaved} />);
  await screen.findByText("alpha");
  expect(screen.queryByRole("button", { name: /Unsaved work/ })).not.toBeInTheDocument();
});

test("unsaved work: the lost-contact bar shows on this screen", async () => {
  mockApi({ "GET /projects": [], "GET /drafts": [] });
  render(<UnsavedWork onBack={noop} />);
  act(() => useConnection.setState({ state: "down" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Lost contact with the app.");
});
