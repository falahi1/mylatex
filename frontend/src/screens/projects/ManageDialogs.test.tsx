import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useConnection } from "../../stores/connection";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { project, readyTex } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { DeleteDialog, RemoveDialog, RenameDialog } from "./ManageDialogs";
import { ProjectList } from "./ProjectList";

const noop = () => {};
const thesis = project({ id: "p1", name: "thesis", path: "C:\\Users\\a\\LaTeX\\thesis", output_slug: "thesis-1" });

beforeEach(() => {
  useProjects.setState({ projects: [thesis], loaded: true, tex: null, texChecking: false, texError: null, drafts: {}, lastBuild: {}, current: null });
  useConnection.getState().reportSuccess();
  useSettings.setState({
    values: { "general.output_root": { value: "C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio\\builds", source: "default" as const } },
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function fail(status: number, code: string, message: string, detail: unknown = null) {
  return () => new Response(JSON.stringify({ code, message, detail }), { status });
}

test("rename: before/after preview of folder and name; no PDF folder (build files are internal)", async () => {
  const user = userEvent.setup();
  const renamed = { ...thesis, name: "report", path: "C:\\Users\\a\\LaTeX\\report", output_slug: "report" };
  const api = mockApi({ "POST /projects/p1/rename": renamed });
  const onDone = vi.fn();
  render(<RenameDialog project={thesis} onDone={onDone} />);

  const input = screen.getByLabelText("New name");
  await user.clear(input);
  await user.type(input, "report");
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("C:\\Users\\a\\LaTeX\\thesis")).toBeInTheDocument();
  expect(within(dialog).getByText("C:\\Users\\a\\LaTeX\\report")).toBeInTheDocument();
  expect(within(dialog).queryByText("PDF folder")).not.toBeInTheDocument();
  expect(within(dialog).queryByText(/builds\\/)).not.toBeInTheDocument();
  expect(within(dialog).getByText("thesis")).toBeInTheDocument();
  expect(within(dialog).getByText("report")).toBeInTheDocument();
  expect(dialog).toHaveTextContent("Drafts and history come along");
  // Old and new are told apart by words (the strikethrough is only an extra cue), inside a description list.
  expect(within(dialog).getAllByText("Before")).toHaveLength(2);
  expect(within(dialog).getAllByText("After")).toHaveLength(2);
  const row = (text: string) => within(dialog).getByText(text).parentElement!;
  expect(row("C:\\Users\\a\\LaTeX\\thesis")).toHaveTextContent(/^BeforeC:/);
  expect(row("C:\\Users\\a\\LaTeX\\report")).toHaveTextContent(/^AfterC:/);
  expect(row("thesis")).toHaveTextContent("Beforethesis");
  expect(row("report")).toHaveTextContent("Afterreport");
  expect(within(dialog).getByText("C:\\Users\\a\\LaTeX\\thesis").closest("dd")).toBe(within(dialog).getByText("Folder").nextElementSibling);
  expect(within(dialog).getByText("C:\\Users\\a\\LaTeX\\thesis").className).toMatch(/before/);

  await user.click(screen.getByRole("button", { name: "Rename" }));
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(api.calls[0]).toEqual({ key: "POST /projects/p1/rename", body: { name: "report" } });
  expect(useProjects.getState().projects[0].name).toBe("report");
});

test("rename refused keeps the dialog open with the locked file named", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => fail(423, "file_locked", "The project folder is in use", { reason: "folder_locked" })()),
  );
  const onDone = vi.fn();
  render(<RenameDialog project={thesis} onDone={onDone} />);
  const input = screen.getByLabelText("New name");
  await user.clear(input);
  await user.type(input, "report");
  await user.click(screen.getByRole("button", { name: "Rename" }));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Nothing was renamed");
  expect(alert).toHaveTextContent("C:\\Users\\a\\LaTeX\\thesis");
  expect(onDone).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});

test("rename refused because the build files are in use names no internal folder", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => fail(423, "file_locked", "The output folder is in use", { reason: "output_locked" })()),
  );
  render(<RenameDialog project={thesis} onDone={noop} />);
  const input = screen.getByLabelText("New name");
  await user.clear(input);
  await user.type(input, "report");
  await user.click(screen.getByRole("button", { name: "Rename" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Nothing was renamed. The project's PDF is open in another program. Close it, then try again.",
  );
});

test("rename while building: says it waits for the build or Stop", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("fetch", vi.fn(async () => fail(409, "conflict", "A build is running", { build_id: "b1" })()));
  render(<RenameDialog project={thesis} onDone={noop} />);
  const input = screen.getByLabelText("New name");
  await user.clear(input);
  await user.type(input, "report");
  await user.click(screen.getByRole("button", { name: "Rename" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Rename waits for the build to finish, or press Stop");
});

test("duplicate: no dialog, new row selected", async () => {
  const user = userEvent.setup();
  const copy = project({ id: "p2", name: "thesis copy", path: "C:\\Users\\a\\LaTeX\\thesis copy", last_opened_at: "2026-01-01T00:00:00Z" });
  const api = mockApi({
    "GET /projects": [thesis, copy],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "POST /projects/p1/duplicate": copy,
    "GET /projects/p1/builds?limit=1": [],
    "GET /projects/p2/builds?limit=1": [],
  });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("thesis");

  await user.click(screen.getByRole("button", { name: "Actions for thesis" }));
  await user.click(screen.getByRole("menuitem", { name: /Duplicate/ }));

  await waitFor(() => expect(api.keys()).toContain("POST /projects/p1/duplicate"));
  const row = (await screen.findByText("thesis copy")).closest("tr")!;
  await waitFor(() => expect(row).toHaveAttribute("aria-selected", "true"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("project list: Duplicate announces the copy and focuses its row", async () => {
  const user = userEvent.setup();
  const copy = project({ id: "p2", name: "Thesis (copy)", path: "C:\\Users\\a\\LaTeX\\Thesis (copy)", last_opened_at: "2026-01-01T00:00:00Z" });
  mockApi({
    "GET /projects": [thesis, copy],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "POST /projects/p1/duplicate": copy,
    "GET /projects/p1/builds?limit=1": [],
    "GET /projects/p2/builds?limit=1": [],
  });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("thesis");

  await user.click(screen.getByRole("button", { name: "Actions for thesis" }));
  await user.click(screen.getByRole("menuitem", { name: /Duplicate/ }));

  await waitFor(() => expect(screen.getByText("Duplicated as Thesis (copy)")).toBeInTheDocument());
  expect(screen.getByText("Duplicated as Thesis (copy)")).toHaveAttribute("role", "status");
  await waitFor(() => expect(document.activeElement).toBe(document.querySelector('tr[data-id="p2"]')));
});

test("project list: a copy the search hides is not focused later, when the search changes", async () => {
  const user = userEvent.setup();
  const copy = project({ id: "p2", name: "draft", path: "C:\\Users\\a\\LaTeX\\draft", last_opened_at: "2026-01-01T00:00:00Z" });
  mockApi({
    "GET /projects": [thesis, copy],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    "POST /projects/p1/duplicate": copy,
    "GET /projects/p1/builds?limit=1": [],
    "GET /projects/p2/builds?limit=1": [],
  });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("thesis");
  const search = screen.getByRole("searchbox", { name: "Search projects" });
  await user.type(search, "thesis");

  await user.click(screen.getByRole("button", { name: "Actions for thesis" }));
  await user.click(screen.getByRole("menuitem", { name: /Duplicate/ }));
  await waitFor(() => expect(screen.getByText("Duplicated as draft")).toBeInTheDocument());
  expect(document.querySelector('tr[data-id="p2"]')).toBeNull(); // the search hides the copy

  await user.clear(search);
  await waitFor(() => expect(document.querySelector('tr[data-id="p2"]')).not.toBeNull());
  expect(search).toHaveFocus();
});

test("menu order: Rename and Duplicate, then Remove from list, then Delete project", async () => {
  const user = userEvent.setup();
  mockApi({ "GET /projects": [thesis], "GET /drafts": [], "GET /tex/status": readyTex, "GET /projects/p1/builds?limit=1": [] });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("thesis");
  await user.click(screen.getByRole("button", { name: "Actions for thesis" }));
  const labels = screen.getAllByRole("menuitem").map((i) => i.querySelector("span")?.textContent);
  expect(labels).toEqual([
    "Open in new window",
    "Pin",
    "Show folder in Explorer",
    "Open output folder",
    "Rename…",
    "Duplicate",
    "Remove from list…",
    "Delete project…",
  ]);
});

test("F2 on the selected row opens Rename", async () => {
  const user = userEvent.setup();
  mockApi({ "GET /projects": [thesis], "GET /drafts": [], "GET /tex/status": readyTex, "GET /projects/p1/builds?limit=1": [] });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("thesis");
  screen.getAllByRole("row").find((r) => r.hasAttribute("data-id"))!.focus();
  await user.keyboard("{F2}");
  expect(await screen.findByRole("dialog", { name: "Rename project" })).toBeInTheDocument();
});

test("missing folder row: one Locate… button; Remove from list… is in its menu and opens the dialog", async () => {
  const user = userEvent.setup();
  const gone = project({ id: "m", name: "gone", missing: true });
  mockApi({ "GET /projects": [gone], "GET /drafts": [], "GET /tex/status": readyTex, "GET /projects/m/drafts": [] });
  useProjects.setState({ projects: [], loaded: false });
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  const row = (await screen.findByText("Folder not found")).closest("tr")!;
  expect(within(row).getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent)).toEqual([
    "Pin gone",
    "Locate…",
    "Actions for gone",
  ]);
  await user.click(within(row).getByRole("button", { name: "Actions for gone" }));
  await user.click(screen.getByRole("menuitem", { name: /Remove from list…/ }));
  expect(await screen.findByRole("dialog", { name: "Remove from list" })).toBeInTheDocument();
});

test("remove: 'Your files stay where they are'; with drafts the button is disabled until the checkbox is ticked", async () => {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /projects/p1/drafts": [{ path: "main.tex" }, { path: "chapters/intro.tex" }],
    "DELETE /projects/p1?mode=forget&discard_drafts=true": undefined,
    "GET /projects": [],
    "GET /drafts": [],
  });
  const onDone = vi.fn();
  render(<RemoveDialog project={thesis} onDone={onDone} />);

  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("Your files stay where they are");
  expect(await screen.findByText("main.tex")).toBeInTheDocument();
  expect(screen.getByText("chapters/intro.tex")).toBeInTheDocument();
  const button = screen.getByRole("button", { name: "Remove from list" });
  expect(button).toBeDisabled();

  await user.click(screen.getByRole("checkbox", { name: /Discard the unsaved drafts and remove/ }));
  expect(button).toBeEnabled();
  await user.click(button);
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(api.keys()).toContain("DELETE /projects/p1?mode=forget&discard_drafts=true");
  expect(useProjects.getState().projects).toEqual([]);
});

test("remove without drafts: enabled, Cancel is focused, drafts are kept", async () => {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /projects/p1/drafts": [],
    "DELETE /projects/p1?mode=forget&discard_drafts=false": undefined,
    "GET /projects": [],
    "GET /drafts": [],
  });
  const onDone = vi.fn();
  render(<RemoveDialog project={thesis} onDone={onDone} />);
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  const button = screen.getByRole("button", { name: "Remove from list" });
  await waitFor(() => expect(button).toBeEnabled());
  await user.click(button);
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(api.keys()).toContain("DELETE /projects/p1?mode=forget&discard_drafts=false");
});

test("delete: says its build files are cleared, with no PDF folder line, without reading the settings", async () => {
  useSettings.setState({ values: {} });
  const api = mockApi({
    "GET /projects/p1/drafts": [],
    "GET /projects/p1/stats": { file_count: 3, total_bytes: 2048 },
  });
  render(<DeleteDialog project={thesis} onDone={noop} />);
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("Its build files are cleared.")).toBeInTheDocument();
  expect(within(dialog).queryByText("PDF folder")).not.toBeInTheDocument();
  await within(dialog).findByText(/3 files/);
  expect(api.keys()).not.toContain("GET /settings");
});

test("delete with drafts needs the discard checkbox", async () => {
  const user = userEvent.setup();
  const api = mockApi({
    "GET /projects/p1/drafts": [{ path: "main.tex" }],
    "GET /projects/p1/stats": { file_count: 3, total_bytes: 2048 },
    "DELETE /projects/p1?mode=delete&discard_drafts=true": undefined,
    "GET /projects": [],
    "GET /drafts": [],
  });
  const onDone = vi.fn();
  render(<DeleteDialog project={thesis} onDone={onDone} />);
  await screen.findByText("main.tex");
  const button = screen.getByRole("button", { name: "Move to Recycle Bin" });
  expect(button).toBeDisabled();
  await user.click(screen.getByRole("checkbox", { name: /Discard the unsaved draft and remove/ }));
  await user.click(button);
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(api.keys()).toContain("DELETE /projects/p1?mode=delete&discard_drafts=true");
});

test("delete: shows path, file count and size; Cancel is focused; trash_unavailable shows 'Nothing was deleted'", async () => {
  const user = userEvent.setup();
  let first = true;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api\/v1/, "")}`;
      if (key === "GET /projects/p1/drafts") return new Response("[]");
      if (key === "GET /projects/p1/stats") return new Response(JSON.stringify({ file_count: 12, total_bytes: 3_250_000 }));
      if (key.startsWith("DELETE") && first) {
        first = false;
        return fail(409, "trash_unavailable", "Recycle Bin is not available", { path: "X:\\p" })();
      }
      return new Response(JSON.stringify({ code: "not_found", message: key }), { status: 404 });
    }),
  );
  const onDone = vi.fn();
  render(<DeleteDialog project={thesis} onDone={onDone} />);

  const dialog = screen.getByRole("dialog");
  expect(await within(dialog).findByText(/12 files, 3\.1\sMB/)).toBeInTheDocument();
  expect(within(dialog).getByText("C:\\Users\\a\\LaTeX\\thesis")).toBeInTheDocument();
  expect(within(dialog).queryByText(/thesis-1/)).not.toBeInTheDocument();
  expect(dialog).toHaveTextContent("Recycle Bin");
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();

  const button = screen.getByRole("button", { name: "Move to Recycle Bin" });
  await waitFor(() => expect(button).toBeEnabled());
  await user.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was deleted");
  expect(onDone).not.toHaveBeenCalled();
  expect(useProjects.getState().projects).toHaveLength(1);
});
