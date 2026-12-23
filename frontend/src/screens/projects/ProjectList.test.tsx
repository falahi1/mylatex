import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { TexStatus } from "../../api/types";
import { useConnection } from "../../stores/connection";
import { useProjects } from "../../stores/projects";
import { project, readyTex } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { ProjectList } from "./ProjectList";

const noop = () => {};

function routes(extra: Record<string, unknown> = {}) {
  return {
    "GET /projects": [],
    "GET /drafts": [],
    "GET /tex/status": readyTex,
    ...extra,
  };
}

function names() {
  return screen.getAllByRole("button", { name: /^(alpha|bravo|charlie|delta)$/ }).map((b) => b.textContent);
}

beforeEach(() => {
  useProjects.setState({ projects: [], loaded: false, tex: null, texChecking: false, texError: null, drafts: {}, lastBuild: {}, current: null });
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

test("project list: pinned then recent, sorted by last opened", async () => {
  mockApi(
    routes({
      "GET /projects": [
        project({ id: "a", name: "alpha", last_opened_at: "2026-02-01T10:00:00Z" }),
        project({ id: "b", name: "bravo", last_opened_at: "2026-03-01T10:00:00Z" }),
        project({ id: "c", name: "charlie", pinned: true, last_opened_at: "2026-01-01T10:00:00Z" }),
        project({ id: "d", name: "delta", pinned: true, last_opened_at: "2026-01-05T10:00:00Z" }),
      ],
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("charlie");
  expect(names()).toEqual(["delta", "charlie", "bravo", "alpha"]);
  const groups = screen.getAllByRole("rowgroup").slice(1); // the first is the header
  expect(within(groups[0]).getByText("Pinned")).toBeInTheDocument();
  expect(within(groups[1]).getByText("Recent")).toBeInTheDocument();
});

test("project list: long path is truncated from the left", async () => {
  const path = "C:\\Users\\someone\\Documents\\LaTeX\\a\\very\\deep\\folder\\tree\\thesis";
  mockApi(routes({ "GET /projects": [project({ path })] }));
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  const bdi = await screen.findByText(path);
  expect(bdi.tagName).toBe("BDI");
  const holder = bdi.parentElement!;
  expect(holder.style.direction).toBe("rtl");
  expect(holder).toHaveAttribute("title", path);
});

test("project list: missing folder row shows Locate and the kept drafts; Locate relinks after a confirm", async () => {
  const user = userEvent.setup();
  const api = mockApi(
    routes({
      "GET /projects": [project({ id: "m", name: "gone", missing: true })],
      "GET /drafts": [
        { project_id: "m", path: "a.tex" },
        { project_id: "m", path: "b.tex" },
      ],
      "POST /dialog/folder": { path: "D:\\moved\\gone" },
      "POST /projects/m/relink": project({ id: "m", name: "gone", path: "D:\\moved\\gone" }),
      "GET /projects/m/builds?limit=1": [],
      "POST /projects/open": project({ id: "m", name: "gone", path: "D:\\moved\\gone" }),
      "POST /projects/m/drafts/check": [],
      "GET /session": { session: null },
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  expect(await screen.findByText("Folder not found · 2 unsaved drafts kept")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Locate…" }));
  const dialog = await screen.findByRole("dialog", { name: "Locate project" });
  expect(within(dialog).getByText("Is this the same project, moved?")).toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Yes" }));

  await waitFor(() => expect(api.keys()).toContain("POST /projects/m/relink"));
  expect(api.calls.find((c) => c.key === "POST /projects/m/relink")!.body).toEqual({
    new_path: "D:\\moved\\gone",
    same_project: true,
  });
  expect(await screen.findByText("D:\\moved\\gone")).toBeInTheDocument();
  // Restore continues after Locate…: the project is entered in this window and its drafts are checked.
  await waitFor(() => expect(useProjects.getState().current).toBe("m"));
  expect(api.calls.find((c) => c.key === "POST /projects/open")!.body).toEqual({ path: "D:\\moved\\gone" });
  expect(api.keys()).toContain("POST /projects/m/drafts/check");
});

test("project list: a relinked project that fails to open shows an alert", async () => {
  const user = userEvent.setup();
  mockApi(
    routes({
      "GET /projects": [project({ id: "m", name: "gone", missing: true })],
      "POST /dialog/folder": { path: "D:\\moved\\gone" },
      "POST /projects/m/relink": project({ id: "m", name: "gone", path: "D:\\moved\\gone" }),
      "GET /projects/m/builds?limit=1": [],
      "POST /projects/open": () => new Response(JSON.stringify({ code: "io_error", message: "disk says no" }), { status: 500 }),
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await user.click(await screen.findByRole("button", { name: "Locate…" }));
  await user.click(within(await screen.findByRole("dialog", { name: "Locate project" })).getByRole("button", { name: "Yes" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("The folder was found, but the project could not be opened.");
  expect(alert).toHaveTextContent("disk says no");
  expect(useProjects.getState().current).toBeNull();
});

test("project list: Locate… cancelled in the Windows dialog changes nothing", async () => {
  const user = userEvent.setup();
  const api = mockApi(routes({ "GET /projects": [project({ id: "m", missing: true })], "POST /dialog/folder": { path: null } }));
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await user.click(await screen.findByRole("button", { name: "Locate…" }));
  await waitFor(() => expect(api.keys()).toContain("POST /dialog/folder"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("project list: Enter opens, Shift+Enter opens in a new window", async () => {
  const user = userEvent.setup();
  const api = mockApi(
    routes({
      "GET /projects": [
        project({ id: "a", name: "alpha", last_opened_at: "2026-02-01T10:00:00Z" }),
        project({ id: "b", name: "bravo", last_opened_at: "2026-03-01T10:00:00Z" }),
      ],
      "POST /projects/open": project({ id: "a", name: "alpha" }),
    }),
  );
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("alpha");
  const rows = screen.getAllByRole("row").filter((r) => r.hasAttribute("data-id"));
  rows[0].focus();
  await user.keyboard("{ArrowDown}");
  expect(rows[1]).toHaveFocus();
  expect(rows[1]).toHaveAttribute("aria-selected", "true");

  await user.keyboard("{Shift>}{Enter}{/Shift}");
  expect(open).toHaveBeenCalledWith("/?project=a", "_blank");

  await user.keyboard("{Enter}");
  await waitFor(() => expect(api.keys()).toContain("POST /projects/open"));
  expect(useProjects.getState().current).toBe("a");
});

test("project list: search filters by name and path", async () => {
  const user = userEvent.setup();
  mockApi(
    routes({
      "GET /projects": [
        project({ id: "a", name: "alpha", path: "C:\\work\\one" }),
        project({ id: "b", name: "bravo", path: "C:\\lab\\notes" }),
      ],
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("alpha");
  const box = screen.getByRole("searchbox", { name: "Search projects" });
  await user.type(box, "ALP");
  expect(names()).toEqual(["alpha"]);
  await user.clear(box);
  await user.type(box, "lab");
  expect(names()).toEqual(["bravo"]);
  await user.clear(box);
  await user.type(box, "zzz");
  expect(screen.getByText("No projects match “zzz”.")).toBeInTheDocument();
});

test("project list: Ctrl+N opens New project, Ctrl+O starts Open folder, Ctrl+F focuses search", async () => {
  const user = userEvent.setup();
  mockApi(routes({ "GET /projects": [project()] }));
  const onNew = vi.fn();
  const onOpen = vi.fn();
  render(<ProjectList onNewProject={onNew} onOpenFolder={onOpen} onImportZip={noop} />);
  await screen.findByText("thesis");
  await user.keyboard("{Control>}n{/Control}");
  expect(onNew).toHaveBeenCalledTimes(1);
  await user.keyboard("{Control>}o{/Control}");
  expect(onOpen).toHaveBeenCalledTimes(1);
  await user.keyboard("{Control>}f{/Control}");
  expect(screen.getByRole("searchbox")).toHaveFocus();
});

test("project list: empty state copy and buttons", async () => {
  const user = userEvent.setup();
  mockApi(routes());
  const onNew = vi.fn();
  const onOpen = vi.fn();
  render(<ProjectList onNewProject={onNew} onOpenFolder={onOpen} onImportZip={noop} />);
  expect(await screen.findByText("No projects yet")).toBeInTheDocument();
  expect(screen.getByText(/A project is a folder with your \.tex files/)).toBeInTheDocument();
  const empty = screen.getByRole("heading", { name: "No projects yet" }).parentElement!;
  await user.click(within(empty).getByRole("button", { name: "New project" }));
  await user.click(within(empty).getByRole("button", { name: "Open folder…" }));
  expect(onNew).toHaveBeenCalledTimes(1);
  expect(onOpen).toHaveBeenCalledTimes(1);
});

test("project list: TeX status bar shows ready, checking, or the missing tool with Re-check", async () => {
  const user = userEvent.setup();
  const broken: TexStatus = { ...readyTex, ready: false, tools: { ...readyTex.tools, perl: { path: null, version: null } } };
  let release: (v: TexStatus) => void = () => {};
  const api = mockApi(
    routes({
      "GET /projects": [project()],
      "GET /tex/status?refresh=true": () => new Promise<TexStatus>((r) => (release = r)),
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  expect(await screen.findByText("TeX ready: MiKTeX · latexmk 4.86a · Perl 5.38 · Biber 2.20")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Re-check" }));
  expect(api.keys()).toContain("GET /tex/status?refresh=true");
  expect(screen.getByText("Checking TeX…")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Re-check" })).toBeDisabled();

  await act(async () => release(broken));
  const status = (await screen.findByText("TeX not ready: Perl not found")).closest("footer")!;
  expect(within(status).getByRole("button", { name: "Re-check" })).toBeEnabled();
  // The "Can't compile" banner, under the header, has its own Re-check.
  expect(screen.getByText(/Can't compile: Perl not found/)).toBeInTheDocument();
  expect(screen.getByText("1 project")).toBeInTheDocument();
});

test("project list: a failed TeX check says Couldn't check TeX, and Re-check stays enabled", async () => {
  mockApi(routes({ "GET /tex/status": () => new Response(JSON.stringify({ code: "boom", message: "Network error" }), { status: 500 }) }));
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  const status = await screen.findByText("Couldn't check TeX");
  expect(status).toHaveAttribute("title", "Network error");
  expect(screen.queryByText("Checking TeX…")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Re-check" })).toBeEnabled();
});

test("project list: shows build state, restricted badge and unsaved text", async () => {
  mockApi(
    routes({
      "GET /projects": [project({ id: "a", name: "alpha", trust: "restricted" })],
      "GET /drafts": [{ project_id: "a", path: "x.tex" }],
      "GET /projects/a/builds?limit=1": [{ status: "failed", created_at: "2026-01-01T00:00:00Z", finished_at: "2026-01-01T00:00:00Z" }],
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  expect(await screen.findByText("Restricted")).toBeInTheDocument();
  expect(screen.getByText("unsaved, draft kept")).toBeInTheDocument();
  expect(await screen.findByText(/^Failed · /)).toBeInTheDocument();
});

test("project list: only the name truncates; the Restricted badge and the unsaved dot sit beside it, outside it", async () => {
  mockApi(
    routes({
      "GET /projects": [project({ id: "a", name: "A rather long project name for a narrow window", trust: "restricted" })],
      "GET /drafts": [{ project_id: "a", path: "x.tex" }],
      "GET /projects/a/builds?limit=1": [],
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  const name = await screen.findByRole("button", { name: "A rather long project name for a narrow window" });
  const cell = name.closest("td")!;
  const badge = within(cell).getByText("Restricted");
  const dot = within(cell).getByText("unsaved, draft kept").parentElement!;
  expect(name).toHaveTextContent(/^A rather long project name for a narrow window$/);
  expect(name).not.toContainElement(badge);
  expect(name).not.toContainElement(dot);
  // The name, the badge and the dot share one line inside the cell; the cell itself is not what cuts the text.
  const line = name.parentElement!;
  expect(line).not.toBe(cell);
  expect(badge.parentElement).toBe(line);
  expect(dot.parentElement).toBe(line);
});

test("project list: the row menu pins and reveals", async () => {
  const user = userEvent.setup();
  const api = mockApi(
    routes({
      "GET /projects": [project({ id: "a", name: "alpha" })],
      "PATCH /projects/a": project({ id: "a", name: "alpha", pinned: true }),
      "POST /projects/a/reveal": undefined,
    }),
  );
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await user.click(await screen.findByRole("button", { name: "Actions for alpha" }));
  await user.click(screen.getByRole("menuitem", { name: "Pin" }));
  await waitFor(() => expect(within(screen.getAllByRole("rowgroup")[1]).getByText("Pinned")).toBeInTheDocument());
  expect(api.calls.find((c) => c.key === "PATCH /projects/a")!.body).toEqual({ pinned: true });

  await user.click(screen.getByRole("button", { name: "Actions for alpha" }));
  await user.click(screen.getByRole("menuitem", { name: "Show folder in Explorer" }));
  await waitFor(() => expect(api.keys()).toContain("POST /projects/a/reveal"));
});

test("project list: in a narrow window Open folder…, Import ZIP… and New project show only their icons, names kept", async () => {
  const callbacks: ((e: { contentRect: { width: number } }[]) => void)[] = [];
  const notify = (width: number) => act(() => callbacks.forEach((cb) => cb([{ contentRect: { width } }])));
  class FakeObserver {
    constructor(cb: (e: { contentRect: { width: number } }[]) => void) {
      callbacks.push(cb);
    }
    observe() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", FakeObserver);
  mockApi(routes({ "GET /projects": [project({ id: "a", name: "alpha" })] }));
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={noop} />);
  await screen.findByText("alpha");
  const open = () => screen.getByRole("button", { name: "Open folder…" });
  const zip = () => screen.getByRole("button", { name: "Import ZIP…" });
  const create = () => screen.getAllByRole("button", { name: "New project" })[0];

  notify(1400);
  expect(open()).toHaveTextContent("Open folder…");
  expect(zip()).toHaveTextContent("Import ZIP…");
  expect(create()).toHaveTextContent("New project");

  notify(1000); // the editor's narrow width: e.g. a 1024 px window
  for (const [button, title] of [[open(), "Open folder (Ctrl+O)"], [zip(), "Import ZIP"], [create(), "New project (Ctrl+N)"]] as const) {
    expect(button).toHaveTextContent(/^$/);
    expect(button.querySelector("svg")).not.toBeNull();
    expect(button).toHaveAttribute("title", title);
  }
});

test("project list: Import ZIP… in the header and the empty state chooses one .zip, the same one twice if wanted", async () => {
  const user = userEvent.setup();
  mockApi(routes());
  const onImportZip = vi.fn();
  render(<ProjectList onNewProject={noop} onOpenFolder={noop} onImportZip={onImportZip} />);
  const empty = (await screen.findByRole("heading", { name: "No projects yet" })).parentElement!;
  const input = screen.getByLabelText<HTMLInputElement>("Choose a ZIP to import");
  expect(input).toHaveAttribute("accept", ".zip");
  expect(input).not.toHaveAttribute("multiple");
  const chooser = vi.spyOn(input, "click");
  await user.click(screen.getAllByRole("button", { name: "Import ZIP…" })[0]);
  await user.click(within(empty).getByRole("button", { name: "Import ZIP…" }));
  expect(chooser).toHaveBeenCalledTimes(2);

  const file = new File(["PK"], "thesis.zip");
  await user.upload(input, file);
  expect(input.value).toBe(""); // so that a change event comes for the same file too
  await user.upload(input, file);
  expect(onImportZip.mock.calls).toEqual([[file], [file]]);
});
