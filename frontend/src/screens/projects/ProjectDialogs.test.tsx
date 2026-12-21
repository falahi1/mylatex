import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { project } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { NewProjectDialog } from "./NewProjectDialog";
import { OpenFolderFlow } from "./OpenFolderFlow";

function setting(value: unknown) {
  return { value, source: "default" as const };
}

beforeEach(() => {
  useProjects.setState({ projects: [], current: null });
  useSettings.setState({
    values: {
      "general.default_project_dir": setting("C:\\Users\\a\\Documents\\LaTeX"),
      "general.output_root": setting("C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio\\builds"),
    },
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function errorResponse(status: number, code: string, message: string, detail: unknown = null) {
  return new Response(JSON.stringify({ code, message, detail }), { status });
}

/** mockApi only answers 200; routes that must fail use this stub on top of it. */
function stubFetch(handlers: Record<string, (body: unknown) => Response | Promise<Response>>) {
  const calls: { key: string; body: unknown }[] = [];
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api\/v1/, "")}`;
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ key, body });
    const h = handlers[key];
    return h ? h(body) : new Response(JSON.stringify({ code: "not_found", message: "no route " + key }), { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, keys: () => calls.map((c) => c.key) };
}

const ok = (v: unknown) => new Response(JSON.stringify(v), { status: 200 });

test("new project: preview shows the folder, no PDF folder; Create sends skeleton article by default", async () => {
  const user = userEvent.setup();
  const made = project({ id: "n1", name: "Stress_Report" });
  const api = mockApi({ "POST /projects": made });
  const onCreated = vi.fn();
  render(<NewProjectDialog onClose={() => {}} onCreated={onCreated} />);

  await user.type(screen.getByLabelText("Name"), "Stress_Report");
  expect(screen.getByText("C:\\Users\\a\\Documents\\LaTeX\\Stress_Report")).toBeInTheDocument();
  expect(screen.queryByText(/PDFs go to/)).not.toBeInTheDocument();
  expect(screen.queryByText(/builds\\Stress_Report/)).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Create project" }));
  await waitFor(() => expect(onCreated).toHaveBeenCalledWith(made));
  expect(api.calls[0]).toEqual({
    key: "POST /projects",
    body: { parent_path: "C:\\Users\\a\\Documents\\LaTeX", name: "Stress_Report", skeleton: "article" },
  });
});

test("new project: name clash error from the backend shows under the Name field and keeps the dialog open", async () => {
  const user = userEvent.setup();
  stubFetch({
    "POST /projects": () => errorResponse(409, "target_exists", "A folder with this name already exists", { path: "x" }),
  });
  const onCreated = vi.fn();
  render(<NewProjectDialog onClose={() => {}} onCreated={onCreated} />);
  await user.type(screen.getByLabelText("Name"), "thesis");
  await user.click(screen.getByRole("button", { name: "Create project" }));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent('A folder named "thesis" already exists');
  expect(screen.getByLabelText("Name")).toHaveAccessibleDescription(alert.textContent ?? "");
  expect(screen.getByRole("dialog", { name: "New project" })).toBeInTheDocument();
  expect(onCreated).not.toHaveBeenCalled();
});

test("new project: copy of a project duplicates then renames, and the location field is disabled (beside the original)", async () => {
  const user = userEvent.setup();
  useProjects.setState({ projects: [project({ id: "src", name: "CV", path: "C:\\Docs\\LaTeX\\CV" })] });
  const renamed = project({ id: "dup", name: "CV_2026" });
  const api = mockApi({
    "POST /projects/src/duplicate": project({ id: "dup", name: "CV copy" }),
    "POST /projects/dup/rename": renamed,
  });
  const onCreated = vi.fn();
  render(<NewProjectDialog onClose={() => {}} onCreated={onCreated} />);

  await user.click(screen.getByRole("radio", { name: /Copy of a project/ }));
  const location = screen.getByLabelText("Location");
  expect(location).toBeDisabled();
  expect(location).toHaveAttribute("placeholder", "beside the original");

  await user.type(screen.getByLabelText("Name"), "CV_2026");
  await user.click(screen.getByRole("button", { name: "Create project" }));
  await waitFor(() => expect(onCreated).toHaveBeenCalledWith(renamed));
  expect(api.calls).toEqual([
    { key: "POST /projects/src/duplicate", body: undefined },
    { key: "POST /projects/dup/rename", body: { name: "CV_2026" } },
  ]);
});

test("open folder: shows the waiting state while the Windows dialog is open; Cancel in Windows returns to the list", async () => {
  let answer: (r: Response) => void = () => {};
  stubFetch({ "POST /dialog/folder": () => new Promise<Response>((r) => (answer = r)) });
  const onClose = vi.fn();
  render(<OpenFolderFlow onClose={onClose} onOpened={() => {}} />);

  expect(await screen.findByText("Choose a folder in the Windows dialog")).toBeInTheDocument();
  expect(screen.getByText(/behind this window\. Look in the taskbar\./)).toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();

  answer(ok({ path: null }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
});

test("open folder: a busy Windows dialog keeps the waiting state", async () => {
  stubFetch({ "POST /dialog/folder": () => errorResponse(409, "dialog_busy", "A folder dialog is already open") });
  render(<OpenFolderFlow onClose={() => {}} onOpened={() => {}} />);
  await screen.findByText("Choose a folder in the Windows dialog");
  await new Promise((r) => setTimeout(r, 20));
  expect(screen.getByText("Choose a folder in the Windows dialog")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("open folder: pasted path opens without the Windows dialog", async () => {
  const user = userEvent.setup();
  const opened = project({ id: "o1", path: "C:\\Work\\paper" });
  const api = stubFetch({
    "POST /dialog/folder": () => new Promise<Response>(() => {}),
    "POST /projects/open": () => ok(opened),
  });
  const onOpened = vi.fn();
  render(<OpenFolderFlow onClose={() => {}} onOpened={onOpened} />);

  await user.type(screen.getByLabelText("Or paste a folder path"), "C:\\Work\\paper{Enter}");
  await waitFor(() => expect(onOpened).toHaveBeenCalledWith(opened));
  const open = api.calls.find((c) => c.key === "POST /projects/open");
  expect(open?.body).toEqual({ path: "C:\\Work\\paper", confirm_no_tex: false });
  expect(api.calls.filter((c) => c.key === "POST /dialog/folder")).toHaveLength(1); // only the initial one
});

test("open folder: Cancel, Esc and a pasted path close the Windows dialog too", async () => {
  const user = userEvent.setup();
  const cancels = (api: ReturnType<typeof stubFetch>) => api.keys().filter((k) => k === "POST /dialog/folder/cancel").length;
  for (const how of ["Cancel", "Escape", "paste"] as const) {
    const api = stubFetch({
      "POST /dialog/folder": () => new Promise<Response>(() => {}),
      "POST /dialog/folder/cancel": () => new Response(null, { status: 204 }),
      "POST /projects/open": () => ok(project({ id: "o1" })),
    });
    const onClose = vi.fn();
    const { unmount } = render(<OpenFolderFlow onClose={onClose} onOpened={() => {}} />);
    await screen.findByText("Choose a folder in the Windows dialog");
    if (how === "Cancel") await user.click(screen.getByRole("button", { name: "Cancel" }));
    else if (how === "Escape") await user.keyboard("{Escape}");
    else await user.type(screen.getByLabelText("Or paste a folder path"), "C:\\Work\\paper{Enter}");
    await waitFor(() => expect(cancels(api), how).toBe(1));
    if (how === "paste") expect(api.keys().indexOf("POST /dialog/folder/cancel")).toBeLessThan(api.keys().indexOf("POST /projects/open"));
    else expect(onClose).toHaveBeenCalled();
    unmount();
    vi.unstubAllGlobals();
  }
});

test("open folder: Cancel after the Windows dialog has answered asks nothing more", async () => {
  const user = userEvent.setup();
  const api = stubFetch({
    "POST /dialog/folder": () => ok({ path: "C:/Downloads/figures_only" }),
    "POST /projects/open": () => errorResponse(409, "no_tex_files", "This folder has no .tex files"),
  });
  render(<OpenFolderFlow onClose={() => {}} onOpened={() => {}} />);
  await screen.findByRole("dialog", { name: "This folder has no .tex files" });
  await user.keyboard("{Escape}");
  expect(api.keys()).not.toContain("POST /dialog/folder/cancel");
});

test("new project: closing the dialog while Change… is open closes the Windows dialog", async () => {
  const user = userEvent.setup();
  const api = stubFetch({
    "POST /dialog/folder": () => new Promise<Response>(() => {}),
    "POST /dialog/folder/cancel": () => new Response(null, { status: 204 }),
  });
  const onClose = vi.fn();
  render(<NewProjectDialog onClose={onClose} onCreated={() => {}} />);
  await user.click(screen.getByRole("button", { name: "Change…" }));
  await waitFor(() => expect(api.keys()).toContain("POST /dialog/folder"));
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onClose).toHaveBeenCalled();
  await waitFor(() => expect(api.keys()).toContain("POST /dialog/folder/cancel"));
});

test("open folder: no-tex error asks, Open anyway retries with confirm_no_tex", async () => {
  const user = userEvent.setup();
  const opened = project({ id: "o2" });
  const api = stubFetch({
    "POST /dialog/folder": () => ok({ path: "C:/Downloads/figures_only" }),
    "POST /projects/open": (body) =>
      (body as { confirm_no_tex: boolean }).confirm_no_tex
        ? ok(opened)
        : errorResponse(409, "no_tex_files", "This folder has no .tex files", { path: "C:\\Downloads\\figures_only" }),
  });
  const onOpened = vi.fn();
  render(<OpenFolderFlow onClose={() => {}} onOpened={onOpened} />);

  expect(await screen.findByRole("dialog", { name: "This folder has no .tex files" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Open anyway" }));
  await waitFor(() => expect(onOpened).toHaveBeenCalledWith(opened));
  expect(api.calls.filter((c) => c.key === "POST /projects/open").map((c) => c.body)).toEqual([
    { path: "C:\\Downloads\\figures_only", confirm_no_tex: false },
    { path: "C:\\Downloads\\figures_only", confirm_no_tex: true },
  ]);
});

test("open folder: overlap error names the project and offers Choose another folder", async () => {
  const user = userEvent.setup();
  useProjects.setState({ projects: [project({ id: "cv", name: "CV" })] });
  let dialogs = 0;
  stubFetch({
    "POST /dialog/folder": () => ok({ path: dialogs++ === 0 ? "C:/Docs/LaTeX" : null }),
    "POST /projects/open": () =>
      errorResponse(400, "project_path_not_allowed", "This folder overlaps another project", {
        path: "C:\\Docs\\LaTeX",
        reason: "overlaps_project",
        project_id: "cv",
      }),
  });
  const onClose = vi.fn();
  render(<OpenFolderFlow onClose={onClose} onOpened={() => {}} />);

  expect(await screen.findByRole("dialog", { name: "Can't open this folder" })).toBeInTheDocument();
  expect(screen.getByText("CV")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Choose another folder" }));
  await waitFor(() => expect(dialogs).toBe(2));
  await waitFor(() => expect(onClose).toHaveBeenCalled()); // second Windows dialog was cancelled
});

test("open folder: no main file chosen and several detected candidates ask which is the main file", async () => {
  // Since Phase 2c the backend makes no main file when it can't choose one, so roots is empty.
  const opened = project({ id: "m2", default_root: null, roots: [], main_files: [], selected: null });
  stubFetch({
    "POST /dialog/folder": () => ok({ path: "C:/Docs/thesis" }),
    "POST /projects/open": () => ok(opened),
    "GET /projects/m2/analysis/roots": () =>
      ok([
        { rel_path: "cover.tex", score: 5, reasons: ["top_level"] },
        { rel_path: "thesis.tex", score: 9, reasons: ["top_level"] },
      ]),
  });
  const onOpened = vi.fn();
  render(<OpenFolderFlow onClose={() => {}} onOpened={onOpened} />);
  await screen.findByRole("dialog", { name: "Which file is the main file?" });
  expect(screen.getByRole("radio", { name: /thesis\.tex/ })).toBeChecked();
  expect(screen.getByRole("radio", { name: /cover\.tex/ })).not.toBeChecked();
  expect(onOpened).not.toHaveBeenCalled();
});

test("open folder: a project with a main file opens without asking", async () => {
  const opened = project({ id: "m3" });
  const api = stubFetch({
    "POST /dialog/folder": () => ok({ path: "C:/Docs/thesis" }),
    "POST /projects/open": () => ok(opened),
  });
  const onOpened = vi.fn();
  render(<OpenFolderFlow onClose={() => {}} onOpened={onOpened} />);
  await waitFor(() => expect(onOpened).toHaveBeenCalledWith(opened));
  expect(api.calls.map((c) => c.key)).not.toContain("GET /projects/m3/analysis/roots");
});

test("open folder: several main candidates show the chooser with reasons; the choice is saved as default_root", async () => {
  const user = userEvent.setup();
  const opened = project({ id: "m1", default_root: null, roots: ["thesis.tex", "cover.tex"] });
  const saved = project({ id: "m1", default_root: "cover.tex" });
  const api = stubFetch({
    "POST /dialog/folder": () => ok({ path: "C:/Docs/thesis" }),
    "POST /projects/open": () => ok(opened),
    "GET /projects/m1/analysis/roots": () =>
      ok([
        { rel_path: "thesis.tex", score: 9, reasons: ["top_level", "named_after_folder", "not_included", "mystery"] },
        { rel_path: "cover.tex", score: 5, reasons: ["top_level", "not_included"] },
      ]),
    "PATCH /projects/m1": () => ok(saved),
  });
  const onOpened = vi.fn();
  render(<OpenFolderFlow onClose={() => {}} onOpened={onOpened} />);

  await screen.findByRole("dialog", { name: "Which file is the main file?" });
  expect(screen.getByText("Top level · named after the folder · not included by another file")).toBeInTheDocument();
  expect(screen.getByText("Top level · not included by another file")).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: /thesis\.tex/ })).toBeChecked();

  await user.click(screen.getByRole("radio", { name: /cover\.tex/ }));
  await user.click(screen.getByRole("button", { name: "Open project" }));
  await waitFor(() => expect(onOpened).toHaveBeenCalledWith(saved));
  expect(api.calls.find((c) => c.key === "PATCH /projects/m1")?.body).toEqual({ default_root: "cover.tex" });
});
