import { afterAll, afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { events } from "../../api/events";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { project } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { fakeEvents } from "../../test/socket";
import { MockUpload, mockUploads } from "../../test/upload";
import { useNotices } from "../Notices";
import { ImportZipDialog } from "./ImportZipDialog";

const LATEX = "C:\\Users\\a\\Documents\\LaTeX";
const imported = project({ id: "z1", name: "thesis-main", path: `${LATEX}\\thesis-main`, trust: "restricted" });

beforeAll(() => void vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setTimeout", "clearTimeout"] }));
afterAll(() => void vi.useRealTimers());
beforeEach(() => {
  useProjects.setState({ projects: [], loaded: true, current: null });
  useNotices.setState({ items: [] });
  useSettings.setState({ values: { "general.default_project_dir": { value: LATEX, source: "default" } } });
});
afterEach(async () => {
  events.disconnect();
  vi.restoreAllMocks();
  // An import that still ran was cancelled as its dialog went: its look at the list must not reach the next test.
  await vi.advanceTimersByTimeAsync(10_000);
});

const settle = () => act(async () => {});
const nameField = () => screen.getByLabelText("Name");
const importButton = () => screen.getByRole("button", { name: "Import" });
const cancelKeys = (keys: string[]) => keys.filter((k) => k.endsWith("/cancel") && k.includes("import-zip"));

function show(routes: Record<string, unknown> = {}, file = new File(["PK"], "thesis-main.zip")) {
  const api = mockApi({ "GET /projects": [], "GET /drafts": [], ...routes });
  const sent = mockUploads();
  const socket = fakeEvents();
  const onClose = vi.fn();
  const onOpened = vi.fn();
  const view = render(<ImportZipDialog file={file} onClose={onClose} onOpened={onOpened} />);
  const emit = (importId: string | null, done: number, total: number) =>
    act(() => socket.emit("import.progress", { import_id: importId, done_bytes: done, total_bytes: total }));
  return { api, sent, emit, onClose, onOpened, view, file, user: userEvent.setup() };
}

/** Shows the dialog, presses Import and lets the request be answered with this error. */
async function refused(status: number, code: string, detail: unknown = null, message = "From the backend") {
  const t = show();
  await t.user.click(importButton());
  await t.sent[0].answer(status, { code, message, detail });
  return t;
}

test("import zip: shows the file, a name from it, the default location and the Restricted note", () => {
  show({}, new File([new Uint8Array(2048)], "thesis-main.zip"));
  expect(screen.getByRole("dialog", { name: "Import ZIP" })).toBeInTheDocument();
  expect(screen.getByText("thesis-main.zip")).toBeInTheDocument();
  expect(screen.getByText("(2.0 KB)")).toBeInTheDocument();
  expect(nameField()).toHaveValue("thesis-main");
  expect(nameField()).toHaveFocus();
  expect(screen.getByLabelText("Location")).toHaveValue(LATEX);
  expect(
    screen.getByText("The project opens as Restricted: it can't run shell commands or its own latexmkrc until you trust it."),
  ).toBeInTheDocument();
});

test.each([
  ["Thesis.ZIP", "Thesis"],
  ['a:b*c?"d<e>f|g.zip', "a_b_c__d_e_f_g"],
  ["draft..zip", "draft_"],
  ["paper.v2.zip", "paper.v2"],
])("import zip: %j suggests the name %j", (file, name) => {
  show({}, new File(["PK"], file));
  expect(nameField()).toHaveValue(name);
});

test("import zip: Import posts the file with encoded parameters, a double click only once", async () => {
  const t = show();
  await t.user.clear(nameField());
  await t.user.type(nameField(), "R&D 50% #1");
  await t.user.dblClick(importButton());
  fireEvent.submit(nameField().closest("form")!);
  expect(t.sent).toHaveLength(1);
  const { method, url, body, params } = t.sent[0];
  expect(method).toBe("POST");
  expect(url).toMatch(/^\/api\/v1\/projects\/import-zip\?/);
  expect(url).toContain("R%26D%2050%25%20%231");
  expect(body).toBe(t.file);
  expect(params.get("parent_path")).toBe(LATEX);
  expect(params.get("name")).toBe("R&D 50% #1");
  expect(params.get("confirm_no_tex")).toBe("false");
  expect(params.get("import_id")).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
  expect(nameField()).toBeDisabled();
});

test("import zip: Import needs a name and a location", async () => {
  const t = show();
  await t.user.clear(nameField());
  expect(importButton()).toBeDisabled();
  await t.user.type(nameField(), "x");
  await t.user.clear(screen.getByLabelText("Location"));
  expect(importButton()).toBeDisabled();
});

test("import zip: Change… picks the location, and closing meanwhile closes the Windows dialog", async () => {
  let answer: (v: unknown) => void = () => {};
  const t = show({ "POST /dialog/folder": () => new Promise((r) => (answer = r)), "POST /dialog/folder/cancel": undefined });
  await t.user.click(screen.getByRole("button", { name: "Change…" }));
  expect(importButton()).toBeDisabled();
  await act(async () => answer({ path: "D:/Work" }));
  expect(screen.getByLabelText("Location")).toHaveValue("D:\\Work");
  await t.user.click(screen.getByRole("button", { name: "Change…" }));
  await t.user.keyboard("{Escape}");
  expect(t.api.keys()).toContain("POST /dialog/folder/cancel");
  expect(t.onClose).toHaveBeenCalledTimes(1);
});

test("import zip: uploading, checking and unpacking, with the percentage of this import only", async () => {
  const t = show();
  const status = screen.getByRole("status");
  expect(status).toBeEmptyDOMElement();
  await t.user.click(importButton());
  const id = t.sent[0].params.get("import_id");
  const bar = () => screen.getByRole("progressbar");
  expect(status).toHaveTextContent(/^Uploading…$/);

  t.sent[0].progress(50, 200);
  expect(screen.getByText("25%")).toBeInTheDocument();
  expect(bar()).toHaveAttribute("aria-valuenow", "25");
  expect(status).toHaveTextContent(/^Uploading…$/); // the figure is not read out at every step

  t.sent[0].progress(200, 200);
  expect(status).toHaveTextContent(/^Checking the ZIP…$/);
  expect(bar()).not.toHaveAttribute("aria-valuenow");
  expect(screen.queryByText("100%")).not.toBeInTheDocument();

  t.emit("another", 5, 10);
  expect(status).toHaveTextContent(/^Checking the ZIP…$/);
  t.emit(id, 0, 1000);
  expect(status).toHaveTextContent(/^Unpacking…$/);
  expect(screen.getByText("0%")).toBeInTheDocument();
  t.emit(id, 999, 1000);
  t.emit("another", 5, 10);
  expect(bar()).toHaveAttribute("aria-valuenow", "99");
  t.sent[0].progress(200, 200); // late news of the upload changes nothing
  expect(status).toHaveTextContent(/^Unpacking…$/);
});

test("import zip: a ZIP that unpacks to nothing shows no percentage", async () => {
  const t = show();
  await t.user.click(importButton());
  t.emit(t.sent[0].params.get("import_id"), 0, 0);
  expect(screen.getByRole("status")).toHaveTextContent("Unpacking…");
  expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  expect(screen.queryByText(/%/)).not.toBeInTheDocument();
});

test.each(["Cancel", "Close", "Escape"])("import zip: %s while it runs cancels, aborts, closes and reloads the list", async (how) => {
  const t = show();
  await t.user.click(importButton());
  if (how === "Escape") await t.user.keyboard("{Escape}");
  else await t.user.click(screen.getByRole("button", { name: how }));
  const id = t.sent[0].params.get("import_id");
  expect(cancelKeys(t.api.keys())).toEqual([`POST /projects/import-zip/${id}/cancel`]);
  expect(t.sent[0].aborted).toBe(true);
  expect(t.onClose).toHaveBeenCalledTimes(1);
  t.view.unmount();
  await waitFor(() => expect(t.api.keys()).toContain("GET /projects"));
  expect(cancelKeys(t.api.keys())).toHaveLength(1);
  expect(useNotices.getState().items).toEqual([]);
});

const FINISHED = "The import had already finished. thesis-main is in the project list.";
const noticeTexts = () => useNotices.getState().items.map((n) => n.text);
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
/** Import, then Cancel before the answer. */
function importAndCancel() {
  fireEvent.click(importButton());
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
}

test("import zip: a cancel that came too late is told as an import, even if the project is listed a moment later", async () => {
  let asked = 0;
  const t = show({ "GET /projects": () => (asked++ === 0 ? [] : [imported]) });
  fireEvent.click(importButton());
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  t.view.unmount();
  await pass(3000);
  expect(asked).toBe(2);
  expect(noticeTexts()).toEqual([FINISHED]);
  expect(t.onOpened).not.toHaveBeenCalled();
});

test("import zip: a late cancel finds the project though the backend stores its path in another form", async () => {
  const t = show({ "GET /projects": [{ ...imported, path: "E:\\Real\\thesis-main" }] });
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: "D:/x/../Work" } });
  importAndCancel();
  t.view.unmount();
  await pass(0);
  expect(noticeTexts()).toEqual([FINISHED]);
});

test("import zip: a late cancel finds a project that a reload has already listed", async () => {
  const t = show({ "GET /projects": [imported] });
  fireEvent.click(importButton());
  act(() => useProjects.setState({ projects: [imported] }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  t.view.unmount();
  await pass(0);
  expect(noticeTexts()).toEqual([FINISHED]);
});

test("import zip: after a cancel, a project known before the import or with another name is not taken for it", async () => {
  const old = project({ id: "old", name: "thesis-main", path: "E:\\thesis-main" });
  useProjects.setState({ projects: [old] });
  const t = show({ "GET /projects": [old, project({ id: "new", name: "other" })] });
  importAndCancel();
  t.view.unmount();
  await pass(10_000);
  expect(noticeTexts()).toEqual([]);
});

test("import zip: after a cancel, nothing is claimed if the list had never been read before the import", async () => {
  useProjects.setState({ loaded: false });
  const t = show({ "GET /projects": [imported] });
  importAndCancel();
  t.view.unmount();
  await pass(10_000);
  expect(noticeTexts()).toEqual([]);
  expect(useProjects.getState().projects).toEqual([imported]);
});

test("import zip: a project listed only 5 s after a cancel is still told", async () => {
  let listed: unknown[] = [];
  const t = show({ "GET /projects": () => listed });
  importAndCancel();
  t.view.unmount();
  await pass(4000);
  listed = [imported];
  await pass(500);
  expect(noticeTexts()).toEqual([]);
  await pass(1000);
  expect(noticeTexts()).toEqual([FINISHED]);
  await pass(10_000);
  expect(noticeTexts()).toHaveLength(1);
});

test("import zip: the next import isn't mistaken for the cancelled one, and the list is still reloaded", async () => {
  let listed: unknown[] = [];
  const t = show({ "GET /projects": () => listed });
  importAndCancel();
  t.view.unmount();
  await pass(0);
  render(<ImportZipDialog file={t.file} onClose={() => {}} onOpened={() => {}} />);
  fireEvent.click(importButton());
  listed = [imported];
  await pass(10_000);
  expect(useProjects.getState().projects).toEqual([imported]);
  expect(noticeTexts()).toEqual([]);
});

test("import zip: a running import is cancelled when its dialog is taken away, and leaving the page asks first", async () => {
  const t = show();
  const leaving = () => {
    const e = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(e);
    return e.defaultPrevented;
  };
  expect(leaving()).toBe(false);
  await t.user.click(importButton());
  expect(leaving()).toBe(true);
  t.view.unmount();
  expect(t.sent[0].aborted).toBe(true);
  expect(cancelKeys(t.api.keys())).toHaveLength(1);
  expect(leaving()).toBe(false);
});

test("import zip: Cancel before Import sends nothing", async () => {
  const t = show();
  await t.user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(t.onClose).toHaveBeenCalledTimes(1);
  expect(t.sent).toEqual([]);
  expect(cancelKeys(t.api.keys())).toEqual([]);
});

test("import zip: a taken name shows under Name; editing clears it and Import works again", async () => {
  const t = await refused(409, "target_exists", { path: "x" });
  const text = `A folder named "thesis-main" already exists in ${LATEX}. Choose another name.`;
  expect(screen.getByRole("alert")).toHaveTextContent(text);
  expect(nameField()).toHaveAccessibleDescription(text);
  expect(nameField()).toHaveFocus();
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  await t.user.type(nameField(), "2");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await t.user.click(importButton());
  expect(t.sent[1].params.get("name")).toBe("thesis-main2");
  expect(t.sent[1].params.get("import_id")).not.toBe(t.sent[0].params.get("import_id"));
});

test("import zip: a refused name shows under Name", async () => {
  await refused(400, "path_outside_project", { name: "con" });
  expect(nameField()).toHaveAccessibleDescription(/^That name can't be used for a folder\./);
});

test.each([
  [404, "not_found", { path: "x" }, `The folder ${LATEX} doesn't exist. Choose another location.`],
  [400, "project_path_not_allowed", { path: "x" }, "From the backend. Choose another location."],
  [
    400,
    "project_path_not_allowed",
    { path: "x", reason: "overlaps_project", project_id: "cv" },
    "This location overlaps CV, which is already a project. Projects can't be inside each other. Choose another location.",
  ],
  [
    400,
    "project_path_not_allowed",
    { path: "x", reason: "overlaps_project", project_id: "unknown" },
    "This location overlaps a folder that is already a project. Projects can't be inside each other. Choose another location.",
  ],
  [
    423,
    "file_locked",
    { reason: "locked" },
    "MyLaTeX couldn't write there: the folder is locked or not writable. Try again, or choose another location.",
  ],
])("import zip: %i %s %j shows at the location", async (status, code, detail, text) => {
  useProjects.setState({ projects: [project({ id: "cv", name: "CV" })] });
  await refused(status, code, detail);
  expect(screen.getByRole("alert")).toHaveTextContent(text);
  expect(screen.getByLabelText("Location")).toHaveAccessibleDescription(text);
  expect(screen.getByLabelText("Location")).toHaveFocus();
  expect(nameField()).not.toHaveAttribute("aria-invalid");
});

test.each([
  [409, "import_busy", null, "Another ZIP is being imported. Wait for it to finish, then try again."],
  [409, "import_cancelled", null, "The import was stopped, and nothing was imported. Try again."],
  [413, "file_too_large", { limit_bytes: 512 * 1024 ** 2 }, "The ZIP is too large. The limit is 512 MB."],
  [507, "disk_full", null, "There isn't enough disk space to import the ZIP. Free some space, then try again."],
  [500, "file_operation_failed", null, "From the backend. Try again, or choose another location."],
  [422, "invalid_request", { errors: [] }, "From the backend"],
])("import zip: %i %s is explained in the dialog", async (status, code, detail, text) => {
  await refused(status, code, detail);
  expect(screen.getByRole("alert")).toHaveTextContent(text);
  expect(importButton()).toBeEnabled();
});

test("import zip: a lost connection and an unreadable file are told apart", async () => {
  const file = new File(["PK"], "a.zip");
  const t = show({}, file);
  await t.user.click(importButton());
  await t.sent[0].fail();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The connection to MyLaTeX was lost during the import. Look for the project in the list before you try again.",
  );
  file.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException("gone", "NotFoundError")) }) as unknown as Blob;
  await t.user.click(importButton());
  await t.sent[1].fail();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The ZIP can't be read any more. It may have been moved, changed or deleted, or be only in the cloud. Close this and choose it again.",
  );
});

test.each([
  ["not_a_zip", null, "This file isn't a ZIP."],
  ["damaged", null, "The ZIP is damaged. Download it or make it again, then import that one."],
  ["too_large", 2 * 1024 ** 3, "The ZIP is too large: the file, what it unpacks to or its list of files is over the limit of 2.0 GB."],
  ["file_too_large", 512 * 1024 ** 2, "The ZIP holds a file that is too large. The limit for one file is 512 MB."],
  ["too_many", 20000, "The ZIP holds too many files and folders. The limit is 20,000."],
  ["ratio", 200, "The ZIP holds a file that unpacks to more than 200 times its size, as ZIPs made to fill a disk do."],
  ["bad_path", null, "The ZIP holds a path that leads outside its folder or isn't valid."],
  ["bad_name", null, "The ZIP holds a name that Windows can't use."],
  ["link", null, "The ZIP holds a link or a special file. Only ordinary files and folders can be imported."],
  ["encrypted", null, "The ZIP is protected with a password. Make one without a password, then import that one."],
  ["method", null, "The ZIP is packed with a method MyLaTeX can't read. Make it again as an ordinary ZIP."],
  ["duplicate", null, "The ZIP holds names that Windows can't tell apart."],
  ["path_too_long", 259, "A path would be longer than 259 characters. Use a shorter name or location."],
  ["path_too_long", null, "A path would be too long for Windows. Use a shorter name or location."],
  ["disk_space", 3 * 1024 ** 3, "There isn't enough disk space: 3.0 GB must be free. Free some space, or choose another location."],
  ["brand_new", 5, "From the backend"],
])("import zip: refused as %s (limit %j)", async (reason, limit, text) => {
  await refused(422, "zip_refused", { reason, limit, entries: ["../evil.tex", "<b>x</b>"] });
  expect(screen.getByRole("alert")).toHaveTextContent(new RegExp(`^${text.replace(/[.?()]/g, "\\$&")}$`));
  const list = screen.getByRole("list", { name: "Names in the ZIP" });
  expect(within(list).getAllByRole("listitem").map((l) => l.textContent)).toEqual(["../evil.tex", "<b>x</b>"]);
});

test("import zip: a refusal without names shows no list", async () => {
  await refused(422, "zip_refused", { reason: "not_a_zip", limit: null, entries: [] });
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
});

test("import zip: without .tex files it asks, and Import anyway sends the file again", async () => {
  const t = await refused(409, "no_tex_files", { path: "x" });
  expect(screen.getByRole("dialog", { name: "This ZIP has no .tex files. Import anyway?" })).toBeInTheDocument();
  const anyway = screen.getByRole("button", { name: "Import anyway" });
  await t.user.click(anyway); // the second half of a double click on Import
  expect(t.sent).toHaveLength(1);
  anyway.focus();
  await t.user.keyboard("{Enter}");
  expect(t.sent).toHaveLength(2);
  expect(t.sent[1].body).toBe(t.file);
  expect(t.sent[1].params.get("confirm_no_tex")).toBe("true");
  expect(t.sent[1].params.get("import_id")).not.toBe(t.sent[0].params.get("import_id"));
  expect(anyway).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("Uploading…");
  t.emit(t.sent[0].params.get("import_id"), 1, 2);
  expect(screen.getByRole("status")).toHaveTextContent("Uploading…");

  await t.sent[1].answer(409, { code: "target_exists", message: "Taken", detail: { path: "x" } });
  expect(screen.getByRole("dialog", { name: "Import ZIP" })).toBeInTheDocument();
  expect(nameField()).toHaveAccessibleDescription(/already exists/);
  expect(nameField()).toHaveFocus();
});

test("import zip: Cancel at the no-TeX question closes and cancels nothing", async () => {
  const t = await refused(409, "no_tex_files", { path: "x" });
  screen.getByRole("button", { name: "Cancel" }).focus();
  await t.user.keyboard("{Enter}");
  expect(t.onClose).toHaveBeenCalledTimes(1);
  expect(cancelKeys(t.api.keys())).toEqual([]);
});

test("import zip: a project with a main file opens, and the list has it", async () => {
  const t = show({ "GET /projects": [imported] });
  await t.user.click(importButton());
  await t.sent[0].answer(201, { project: imported, guessed_name: null });
  await waitFor(() => expect(t.onOpened).toHaveBeenCalledWith(imported));
  await waitFor(() => expect(useProjects.getState().projects).toEqual([imported]));
  expect(t.onOpened).toHaveBeenCalledTimes(1);
  expect(useNotices.getState().items).toEqual([]);
  t.view.unmount();
  expect(cancelKeys(t.api.keys())).toEqual([]);
  expect(t.sent[0].aborted).toBe(false);
});

test("import zip: once it is imported, Cancel is no longer offered", async () => {
  const t = show({ "GET /projects/z1/analysis/roots": () => new Promise(() => {}) });
  await t.user.click(importButton());
  await t.sent[0].answer(201, { project: { ...imported, default_root: null }, guessed_name: null });
  await settle();
  expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  await t.user.keyboard("{Escape}");
  expect(t.onClose).not.toHaveBeenCalled();
  expect(screen.getByRole("status")).toHaveTextContent("Opening…");
});

test("import zip: several main files ask which one; closing there keeps the project and cancels nothing", async () => {
  const made = { ...imported, default_root: null };
  const t = show({
    "GET /projects/z1/analysis/roots": [
      { rel_path: "cover.tex", score: 5, reasons: ["top_level"] },
      { rel_path: "thesis.tex", score: 9, reasons: ["top_level"] },
    ],
    "PATCH /projects/z1": imported,
  });
  await t.user.click(importButton());
  await t.sent[0].answer(201, { project: made, guessed_name: null });
  expect(await screen.findByRole("dialog", { name: "Which file is the main file?" })).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: /thesis\.tex/ })).toBeChecked();
  expect(t.onOpened).not.toHaveBeenCalled();
  screen.getByRole("button", { name: "Open project" }).focus();
  await t.user.keyboard("{Enter}");
  await waitFor(() => expect(t.onOpened).toHaveBeenCalledWith(imported));
  expect(t.api.calls.find((c) => c.key === "PATCH /projects/z1")!.body).toEqual({ default_root: "thesis.tex" });
  await t.user.keyboard("{Escape}");
  expect(t.onClose).toHaveBeenCalledTimes(1);
  expect(cancelKeys(t.api.keys())).toEqual([]);
});

test("import zip: names that may be read wrongly give a notice with the example", async () => {
  const t = show();
  await t.user.click(importButton());
  await t.sent[0].answer(201, { project: imported, guessed_name: "B\u00f6hm.tex" });
  await waitFor(() => expect(t.onOpened).toHaveBeenCalled());
  expect(useNotices.getState().items).toEqual([
    expect.objectContaining({ text: "Some names in the ZIP may look wrong, for example \u2068B\u00f6hm.tex\u2069", persistent: true }),
  ]);
  expect(MockUpload.all).toHaveLength(1);
});
