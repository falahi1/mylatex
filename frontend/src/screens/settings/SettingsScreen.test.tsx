import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../../App";
import { events } from "../../api/events";
import type { SettingValue } from "../../api/types";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { editorRoutes } from "../../test/editor";
import { project, readyTex, settingsBody } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { SettingsScreen } from "./SettingsScreen";

type Over = Record<string, { value: unknown; source: SettingValue["source"] }>;

/** A small settings backend: global values, and p1's overrides on top of them; null removes a value. */
function fakeSettings(globalOver: Over = {}, overrides: Record<string, unknown> = {}) {
  const defaults = settingsBody();
  const global = settingsBody(globalOver);
  const forProject = () =>
    Object.fromEntries(
      Object.entries(global).map(([k, v]) => [k, k in overrides ? { ...v, value: overrides[k], source: "project" } : v]),
    );
  return {
    "GET /settings": () => global,
    "PATCH /settings": (body: unknown) => {
      for (const [k, v] of Object.entries(body as Record<string, unknown>)) {
        global[k] = v === null ? defaults[k] : { ...global[k], value: v, source: "global" };
      }
      return global;
    },
    "GET /projects/p1/settings": forProject,
    "PATCH /projects/p1/settings": (body: unknown) => {
      for (const [k, v] of Object.entries(body as Record<string, unknown>)) {
        if (v === null) delete overrides[k];
        else overrides[k] = v;
      }
      return forProject();
    },
  };
}

function routes(extra: Record<string, unknown> = {}) {
  return {
    ...fakeSettings(),
    "GET /tex/status": readyTex,
    "GET /tex/status?refresh=true": readyTex,
    "GET /app/status": { previous_exit: "clean", notices: [], data_dir: "C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio", version: "0.1.0" },
    "GET /projects/p1/analysis/roots": [{ rel_path: "main.tex", score: 9, reasons: [] }],
    ...extra,
  };
}

const noop = () => {};
const row = (name: string) => screen.getByRole("group", { name });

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

/** Canvas text widths: a name in `installed` changes the width, any other falls back to the generic family. */
function fakeCanvas(installed: string[]) {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function () {
    const ctx = {
      font: "",
      measureText: () => ({
        width: installed.some((n) => ctx.font.includes(`"${n}"`)) ? 777 : ctx.font.includes("serif") ? 500 : 400,
      }),
    };
    return ctx as unknown as CanvasRenderingContext2D;
  } as never);
}

beforeEach(() => {
  useProjects.setState({ projects: [project()], current: "p1", loaded: true, tex: readyTex, texChecking: false, texError: null, drafts: {}, lastBuild: {} });
  useSettings.setState({ values: {}, project: null });
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.documentElement.removeAttribute("style");
  document.documentElement.classList.remove("dark");
});

test("settings: every setting shows its source; Reset sends the default; Override and Reset to <value> in project scope", async () => {
  const user = userEvent.setup();
  const api = mockApi(routes(fakeSettings({ "compile.timeout_s": { value: 200, source: "global" } })));
  render(<SettingsScreen scope="all" onBack={noop} />);

  expect(await screen.findByRole("group", { name: "Time limit" })).toHaveTextContent("Changed");
  const shown = Array.from(document.querySelectorAll<HTMLElement>("[data-setting]"));
  expect(shown.map((r) => r.dataset.setting).sort()).toEqual(Object.keys(settingsBody()).sort());
  for (const r of shown) expect(r).toHaveTextContent(/Default|Changed/);
  expect(row("Memory limit")).toHaveTextContent("Default");

  await user.click(within(row("Time limit")).getByRole("button", { name: /^Reset/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "compile.timeout_s": null } });
  await waitFor(() => expect(row("Time limit")).toHaveTextContent("Default"));

  await user.click(screen.getByRole("radio", { name: "This project: thesis" }));
  expect(screen.queryByRole("group", { name: "Interface font" })).not.toBeInTheDocument();
  const limit = await screen.findByRole("group", { name: "Time limit" });
  expect(limit).toHaveTextContent("All projects: 120 s");
  expect(within(limit).getByRole("spinbutton")).toBeDisabled();

  await user.click(within(limit).getByRole("button", { name: /^Override/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "compile.timeout_s": 120 } });
  await waitFor(() => expect(row("Time limit")).toHaveTextContent("This project"));
  const field = within(row("Time limit")).getByRole("spinbutton");
  await user.clear(field);
  await user.type(field, "300{Enter}");
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "compile.timeout_s": 300 } });

  await user.click(await within(row("Time limit")).findByRole("button", { name: /^Reset to 120\ss/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "compile.timeout_s": null } });
  await waitFor(() => expect(row("Time limit")).toHaveTextContent("All projects: 120 s"));
  // The project's changes never touch the value for all projects.
  expect(api.keys().filter((k) => k === "PATCH /settings")).toHaveLength(1);
});

test("settings: after Reset, the setting's control has the focus (or Override when the control is locked)", async () => {
  const user = userEvent.setup();
  mockApi(routes(fakeSettings({ "compile.timeout_s": { value: 200, source: "global" } }, { "compile.memory_mb": 2048 })));
  render(<SettingsScreen scope="all" onBack={noop} />);
  await user.click(await within(await screen.findByRole("group", { name: "Time limit" })).findByRole("button", { name: /^Reset/ }));
  await waitFor(() => expect(row("Time limit")).toHaveTextContent("Default"));
  expect(within(row("Time limit")).getByRole("spinbutton")).toHaveFocus();

  // This project: Reset to <value> locks the control again, so Override has the focus.
  await user.click(screen.getByRole("radio", { name: "This project: thesis" }));
  await user.click(await within(await screen.findByRole("group", { name: "Memory limit" })).findByRole("button", { name: /^Reset to/ }));
  await waitFor(() => expect(row("Memory limit")).toHaveTextContent(/All projects/));
  expect(within(row("Memory limit")).getByRole("button", { name: /^Override/ })).toHaveFocus();
});

test("settings: About reads the version each time; a failed read says Unknown with Retry", async () => {
  const user = userEvent.setup();
  let up = false;
  const status = { previous_exit: "clean", notices: [], data_dir: "C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio", version: "0.1.0" };
  const api = mockApi(
    routes({
      "GET /app/status": () => (up ? status : new Response(JSON.stringify({ code: "internal", message: "Boom" }), { status: 500 })),
    }),
  );
  const first = render(<SettingsScreen scope="all" onBack={noop} section="about" />);
  await waitFor(() => expect(within(row("Version")).getByText("Unknown")).toBeInTheDocument());
  expect(within(row("App data folder")).getByText("Unknown")).toBeInTheDocument();
  up = true;
  await user.click(within(row("Version")).getByRole("button", { name: "Retry reading the version" }));
  expect(await within(row("Version")).findByText("0.1.0")).toBeInTheDocument();
  first.unmount();

  // Shown again: read again, not taken from an earlier answer.
  const before = api.keys().filter((k) => k === "GET /app/status").length;
  render(<SettingsScreen scope="all" onBack={noop} section="about" />);
  expect(await within(await screen.findByRole("group", { name: "Version" })).findByText("0.1.0")).toBeInTheDocument();
  expect(api.keys().filter((k) => k === "GET /app/status").length).toBeGreaterThan(before);
});

test("settings: General shows the Build folder with its path; no fallback line when the usual folder is used", async () => {
  mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const build = within(await screen.findByRole("group", { name: "Build folder" }));
  expect(build.getByRole("textbox")).toHaveValue("C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio\\builds");
  expect(screen.queryByRole("group", { name: "Output folder" })).not.toBeInTheDocument();
  await waitFor(() => expect(build.queryByText(/Build files are kept in/)).not.toBeInTheDocument());
});

test("settings: the Build folder says once why its fallback is used", async () => {
  const fallback = "C:\\ProgramData\\LocalLaTeXStudio\\builds\\0123456789ab";
  const status = { previous_exit: "clean", notices: [], data_dir: "C:\\Users\\Zoë\\AppData\\Local\\LocalLaTeXStudio", build_root_reason: "not ascii" };
  mockApi(routes({ ...fakeSettings({ "general.output_root": { value: fallback, source: "default" } }), "GET /app/status": status }));
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const build = await screen.findByRole("group", { name: "Build folder" });
  expect(
    await within(build).findByText(
      `Build files are kept in ${fallback}, because your user folder name has characters LaTeX tools can't use.`,
    ),
  ).toBeInTheDocument();
});

test("settings: with no usable build folder, the Build folder row asks for one", async () => {
  const status = { previous_exit: "clean", notices: [], data_dir: "C:\\Users\\Zoë\\AppData\\Local\\LocalLaTeXStudio", build_root_reason: "not yours" };
  mockApi(routes({ ...fakeSettings({ "general.output_root": { value: null, source: "default" } }), "GET /app/status": status }));
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const build = await screen.findByRole("group", { name: "Build folder" });
  expect(await within(build).findByText(/Choose a Build folder/)).toBeInTheDocument();
  expect(within(build).getByRole("textbox")).toHaveValue("");
});

test("settings: General shows the size of the build files; Clear build files clears them and shows the new size", async () => {
  const user = userEvent.setup();
  let bytes = 340 * 1024 * 1024;
  const api = mockApi(
    routes({
      "GET /builds/cache": () => ({ bytes, folder: "C:\\b", fallback_reason: null }),
      "POST /builds/cache/clear": () => {
        const freed = bytes;
        bytes = 12 * 1024;
        return { freed };
      },
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const files = await screen.findByRole("group", { name: "Build files" });
  expect(await within(files).findByText("340 MB")).toBeInTheDocument();
  await user.click(within(files).getByRole("button", { name: "Clear build files" }));
  expect(await within(files).findByText("12 KB")).toBeInTheDocument();
  expect(within(files).getByRole("status")).toHaveTextContent("Freed 340 MB.");
  expect(api.keys()).toContain("POST /builds/cache/clear");
});

test("settings: Clear build files says so when nothing could be cleared", async () => {
  const user = userEvent.setup();
  mockApi(
    routes({
      "GET /builds/cache": { bytes: 73 * 1024, folder: "C:\\b", fallback_reason: null },
      "POST /builds/cache/clear": { freed: 0 },
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const files = await screen.findByRole("group", { name: "Build files" });
  await user.click(await within(files).findByRole("button", { name: "Clear build files" }));
  await waitFor(() =>
    expect(within(files).getByRole("status")).toHaveTextContent("Nothing to clear: open projects keep their build files."),
  );
  expect(within(files).getByText("73 KB")).toBeInTheDocument();
});

test("settings: Clear build files says why it failed, under the row, and keeps the size", async () => {
  const user = userEvent.setup();
  mockApi(
    routes({
      "GET /builds/cache": { bytes: 340 * 1024 * 1024, folder: "C:\\b", fallback_reason: null },
      "POST /builds/cache/clear": new Response(JSON.stringify({ code: "file_locked", message: "A build file is open in another program." }), { status: 423 }),
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const files = await screen.findByRole("group", { name: "Build files" });
  await user.click(await within(files).findByRole("button", { name: "Clear build files" }));
  expect(await within(files).findByRole("alert")).toHaveTextContent("A build file is open in another program.");
  expect(within(files).getByText("340 MB")).toBeInTheDocument();
});

test("settings: the build file limits are set here, with a source and Reset; an out-of-range number is refused under the row", async () => {
  const user = userEvent.setup();
  const api = mockApi(routes({ "GET /builds/cache": { bytes: 0, folder: "C:\\b", fallback_reason: null } }));
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const days = await screen.findByRole("group", { name: "Clear build files after" });
  expect(days).toHaveTextContent("Default");
  const field = within(days).getByRole("spinbutton");
  expect(field).toHaveValue(30);
  await user.clear(field);
  await user.type(field, "7{Enter}");
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "build.keep_days": 7 } });
  await waitFor(() => expect(row("Clear build files after")).toHaveTextContent("Changed"));
  await user.click(within(row("Clear build files after")).getByRole("button", { name: /^Reset/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "build.keep_days": null } });

  const mb = row("Limit build files to");
  const mbField = within(mb).getByRole("spinbutton");
  expect(mbField).toHaveValue(2048);
  await user.clear(mbField);
  await user.type(mbField, "50{Enter}");
  expect(await within(mb).findByRole("alert")).toHaveTextContent("Enter a whole number from 100 to 100000.");
  expect(api.calls.filter((c) => JSON.stringify(c.body ?? "").includes("build.max_mb"))).toHaveLength(0);
});

test("settings: Saving PDFs mode and folder with project override", async () => {
  const user = userEvent.setup();
  const api = mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const mode = await screen.findByRole("combobox", { name: "Saving PDFs" });
  expect(mode).toHaveValue("ask");
  expect(within(row("Saving PDFs")).getByRole("option", { name: "Ask where to save each time" })).toBeInTheDocument();
  await user.selectOptions(mode, "Always save to one folder");
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "pdf.save_mode": "folder" } });
  const folder = within(row("PDF folder")).getByRole("textbox");
  expect(folder).toHaveValue("");
  expect(folder).toHaveAttribute("placeholder", "The project folder");
  await user.type(folder, "D:\\Reports{Enter}");
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "pdf.save_folder": "D:\\Reports" } });
  await waitFor(() => expect(row("PDF folder")).toHaveTextContent("Changed"));

  await user.click(screen.getByRole("radio", { name: "This project: thesis" }));
  const own = await screen.findByRole("group", { name: "Saving PDFs" });
  expect(own).toHaveTextContent("All projects: Always save to one folder");
  expect(within(own).getByRole("combobox")).toBeDisabled();
  await user.click(within(own).getByRole("button", { name: /^Override/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "pdf.save_mode": "folder" } });
  await waitFor(() => expect(row("Saving PDFs")).toHaveTextContent("This project"));
  await user.selectOptions(within(row("Saving PDFs")).getByRole("combobox"), "Ask where to save each time");
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "pdf.save_mode": "ask" } });
  await user.click(await within(row("PDF folder")).findByRole("button", { name: /^Override/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "pdf.save_folder": "D:\\Reports" } });
});

test("settings: overriding a folder that is the project folder by default stores that folder", async () => {
  const user = userEvent.setup();
  const api = mockApi(routes());
  render(<SettingsScreen scope="project" onBack={noop} section="general" />);
  const folder = await screen.findByRole("group", { name: "PDF folder" });
  expect(folder).toHaveTextContent("All projects: The project folder");
  await user.click(within(folder).getByRole("button", { name: /^Override/ }));
  expect(api.calls).toContainEqual({ key: "PATCH /projects/p1/settings", body: { "pdf.save_folder": "C:\\Users\\a\\LaTeX\\thesis" } });
});

test("settings: a limit the backend refuses is said under its row", async () => {
  const user = userEvent.setup();
  const refuse = new Response(JSON.stringify({ code: "invalid_setting", message: "Invalid value for build.max_mb" }), { status: 422 });
  mockApi(routes({ "GET /builds/cache": { bytes: 0, folder: "C:\\b", fallback_reason: null }, "PATCH /settings": refuse }));
  render(<SettingsScreen scope="all" onBack={noop} section="general" />);
  const mb = await screen.findByRole("group", { name: "Limit build files to" });
  const field = within(mb).getByRole("spinbutton");
  await user.clear(field);
  await user.type(field, "500{Enter}");
  expect(await within(mb).findByRole("alert")).toHaveTextContent("Invalid value for build.max_mb");
});

test("settings: a failed load says so with Retry, not Loading… forever", async () => {
  const user = userEvent.setup();
  let up = false;
  const settings = fakeSettings();
  mockApi(
    routes({
      ...settings,
      "GET /settings": () => (up ? settings["GET /settings"]() : new Response(JSON.stringify({ code: "internal", message: "Boom" }), { status: 500 })),
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} />);
  expect(await screen.findByText(/Settings couldn't be loaded\./)).toBeInTheDocument();
  expect(screen.queryByText("Loading settings…")).not.toBeInTheDocument();
  up = true;
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("group", { name: "Time limit" })).toBeInTheDocument();
});

test("settings: a refused value stays in the field, marked and linked to its error, until fixed or Reset", async () => {
  const user = userEvent.setup();
  const settings = fakeSettings({ "compile.timeout_s": { value: 200, source: "global" } });
  const api = mockApi(
    routes({
      ...settings,
      "PATCH /settings": (body: unknown) =>
        "compile.timeout_s" in (body as object) && (body as Record<string, unknown>)["compile.timeout_s"] === 3000
          ? new Response(JSON.stringify({ code: "invalid_setting", message: "That time limit isn't allowed." }), { status: 400 })
          : settings["PATCH /settings"](body),
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} />);

  // Refused here (out of range): the typed value stays, with the error linked to the field.
  const size = within(await screen.findByRole("group", { name: "Code size" })).getByRole("spinbutton");
  await user.clear(size);
  await user.type(size, "99");
  await user.tab();
  expect(size).toHaveValue(99);
  expect(size).toHaveAttribute("aria-invalid", "true");
  expect(size).toHaveAccessibleDescription("Enter a whole number from 8 to 40.");
  // Fixed: the error goes.
  await user.clear(size);
  await user.type(size, "14{Enter}");
  await waitFor(() => expect(within(row("Code size")).queryByRole("alert")).not.toBeInTheDocument());
  expect(size).not.toHaveAttribute("aria-invalid");

  // Refused by the backend: the same.
  const limit = within(row("Time limit")).getByRole("spinbutton");
  await user.clear(limit);
  await user.type(limit, "3000{Enter}");
  expect(await within(row("Time limit")).findByRole("alert")).toHaveTextContent("That time limit isn't allowed.");
  expect(limit).toHaveValue(3000);
  expect(limit).toHaveAttribute("aria-invalid", "true");
  expect(limit).toHaveAccessibleDescription("That time limit isn't allowed.");
  // Reset: the stored default comes back and the error goes.
  await user.click(within(row("Time limit")).getByRole("button", { name: /^Reset/ }));
  await waitFor(() => expect(row("Time limit")).toHaveTextContent("Default"));
  expect(within(row("Time limit")).getByRole("spinbutton")).toHaveValue(120);
  expect(within(row("Time limit")).queryByRole("alert")).not.toBeInTheDocument();
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "compile.timeout_s": null } });
});

test("settings: search filters settings across sections", async () => {
  const user = userEvent.setup();
  mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} />);
  await screen.findByRole("group", { name: "Time limit" });

  await user.type(screen.getByRole("searchbox", { name: "Search settings" }), "wrap");
  expect(screen.getByRole("group", { name: "Wrap long lines" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Editor" })).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Time limit" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Compile" })).not.toBeInTheDocument();

  await user.clear(screen.getByRole("searchbox", { name: "Search settings" }));
  await user.type(screen.getByRole("searchbox", { name: "Search settings" }), "folder");
  expect(screen.getByRole("group", { name: "Default project folder" })).toBeInTheDocument();
  expect(screen.getByRole("group", { name: "TeX folder" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "About and logs" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Appearance" })).not.toBeInTheDocument();

  await user.type(screen.getByRole("searchbox", { name: "Search settings" }), "zzz");
  expect(screen.getByText("No settings match “folderzzz”.")).toBeInTheDocument();
});

test("settings: Esc and Back return to the previous screen", async () => {
  const user = userEvent.setup();
  useProjects.setState({ projects: [], current: null });
  mockApi({ ...routes(), "GET /projects": [], "GET /drafts": [] });
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(await screen.findByRole("heading", { name: "No projects yet" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Settings" }));
  await user.click(await screen.findByRole("button", { name: /^Back/ }));
  expect(await screen.findByRole("heading", { name: "No projects yet" })).toBeInTheDocument();
});

test("settings: Back to the editor keeps its open tabs", async () => {
  const user = userEvent.setup();
  mockApi({
    ...editorRoutes(),
    ...routes(),
    "GET /projects": [project()],
    "GET /drafts": [],
    "GET /projects/p1/file?path=main.tex": { path: "main.tex", content: "a\n", hash: "h1", encoding: "utf-8", eol: "lf", warnings: [] },
  });
  render(<App />);
  await screen.findByRole("region", { name: "Editor" });
  await act(() => useEditor.getState().open("main.tex"));

  await user.click(screen.getByRole("button", { name: "Settings" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
  expect(screen.queryByRole("tablist", { name: "Open files" })).not.toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(await screen.findByRole("tablist", { name: "Open files" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { level: 1, name: "Settings" })).not.toBeInTheDocument();
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["main.tex"]);
});

test("settings: appearance changes apply at once and in other windows (settings.changed)", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("WebSocket", MockSocket);
  MockSocket.instances = [];
  events.connect();
  const socket = MockSocket.instances[0];
  socket.onopen!();
  const fake = fakeSettings();
  const api = mockApi({ ...routes(), ...fake });
  try {
    render(<SettingsScreen scope="all" onBack={noop} />);
    const size = await screen.findByRole("combobox", { name: "Interface size" });
    expect(screen.getByRole("group", { name: "Live preview" })).toBeInTheDocument();

    await user.selectOptions(size, "120");
    expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "ui.scale": 120 } });
    await waitFor(() => expect(document.documentElement.style.getPropertyValue("zoom")).toBe("1.2"));

    // Another window turned the dark theme on: this one follows.
    fake["PATCH /settings"]({ "editor.theme": "dark" });
    act(() => socket.onmessage!({ data: JSON.stringify({ type: "settings.changed", ts: "t", seq: 1, project_id: null }) }));
    await waitFor(() => expect(document.documentElement.classList.contains("dark")).toBe(true));
    expect(screen.getByRole("combobox", { name: "Theme" })).toHaveValue("dark");
  } finally {
    events.disconnect();
  }
});

test("settings: unknown installed font falls back and says so", async () => {
  const user = userEvent.setup();
  fakeCanvas(["Installed Sans"]);
  const api = mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} />);
  const font = await screen.findByRole("combobox", { name: "Interface font" });

  await user.selectOptions(font, "Other installed font…");
  const name = screen.getByRole("textbox", { name: "Interface font name" });
  await user.type(name, "Nope Sans{Enter}");
  expect(within(row("Interface font")).getByText("“Nope Sans” isn't installed on this computer, so IBM Plex Sans stays.")).toBeInTheDocument();
  expect(api.keys()).not.toContain("PATCH /settings");

  await user.clear(name);
  await user.type(name, "Installed Sans{Enter}");
  expect(api.calls).toContainEqual({ key: "PATCH /settings", body: { "ui.font": "Installed Sans" } });
  await waitFor(() => expect(row("Interface font")).not.toHaveTextContent("isn't installed"));
});

test("settings: TeX page shows tools, auto-install read only, Re-check shows the time of the last check", async () => {
  const user = userEvent.setup();
  const startup = "2026-11-19T08:05:00+00:00";
  const later = "2026-11-19T09:41:00+00:00";
  useProjects.setState({ tex: { ...readyTex, checked_at: startup } });
  const api = mockApi(routes({ "GET /tex/status?refresh=true": { ...readyTex, checked_at: later } }));
  render(<SettingsScreen scope="all" section="tex" onBack={noop} />);

  const tools = await screen.findByRole("table", { name: "TeX tools" });
  const latexmk = within(tools).getByRole("row", { name: /latexmk/ });
  expect(latexmk).toHaveTextContent("Needed");
  expect(latexmk).toHaveTextContent("4.86a");
  expect(latexmk).toHaveTextContent("C:");
  expect(within(tools).getByRole("row", { name: /Biber/ })).not.toHaveTextContent("Needed");

  const auto = row("Install missing packages on the fly");
  expect(auto).toHaveTextContent("Never");
  expect(within(auto).queryByRole("combobox")).not.toBeInTheDocument();
  expect(within(auto).queryByRole("checkbox")).not.toBeInTheDocument();
  expect(within(auto).queryByRole("switch")).not.toBeInTheDocument();
  expect(row("Package list")).toHaveTextContent("ready");
  expect(within(row("Package list")).getByRole("button", { name: "Refresh" })).toBeInTheDocument();

  // The check the app made at start-up has its time; a Re-check shows the new one.
  const clock = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
  expect(screen.getByText(`Last checked at ${clock(startup)}`)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Re-check" }));
  expect(api.keys()).toContain("GET /tex/status?refresh=true");
  expect(await screen.findByText(`Last checked at ${clock(later)}`)).toBeInTheDocument();
});

test("settings: the package list says Checking TeX… until the status has come", async () => {
  useProjects.setState({ tex: null });
  mockApi(routes({ "GET /tex/status": () => new Promise(() => {}) }));
  render(<SettingsScreen scope="all" section="tex" onBack={noop} />);
  const list = await screen.findByRole("group", { name: "Package list" });
  expect(list).toHaveTextContent("Checking TeX…");
  expect(list).not.toHaveTextContent("No MiKTeX found");
});

test("settings: TeX section says Couldn't check TeX when the check failed", async () => {
  useProjects.setState({ tex: null });
  mockApi(routes({ "GET /tex/status": () => new Response(JSON.stringify({ code: "boom", message: "Network error" }), { status: 500 }) }));
  render(<SettingsScreen scope="all" section="tex" onBack={noop} />);
  expect(await screen.findByText("Couldn't check TeX: Network error")).toBeInTheDocument();
  const list = screen.getByRole("group", { name: "Package list" });
  expect(list).toHaveTextContent("Couldn't check TeX");
  expect(list).not.toHaveTextContent("Checking TeX…");
});

test("settings: save automatically and compile automatically are not available yet", async () => {
  mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} />);
  for (const name of ["Save files automatically", "Compile automatically"]) {
    const r = await screen.findByRole("group", { name });
    expect(within(r).getByRole("switch")).toBeDisabled();
    expect(r).toHaveTextContent("Not available yet.");
    expect(r).toHaveTextContent("Default");
    expect(within(r).queryByRole("button", { name: /Reset|Override/ })).not.toBeInTheDocument();
  }
});

test("settings: the lost-contact bar shows on the Settings screen", async () => {
  mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} />);
  act(() => useConnection.setState({ state: "down" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Lost contact with the app.");
});

test("settings: trust choices with the shell escape warning", async () => {
  const user = userEvent.setup();
  const api = mockApi({ ...routes(), "PATCH /projects/p1": project({ trust: "trusted_shell" }) });
  render(<SettingsScreen scope="project" onBack={noop} />);

  const trust = await screen.findByRole("radiogroup", { name: "Trust" });
  expect(within(trust).getByRole("radio", { name: /^Trusted$/ })).toBeChecked();
  expect(within(trust).getByRole("radio", { name: /^Restricted/ })).toBeInTheDocument();
  expect(trust).toHaveTextContent("Shell escape lets the document run programs on your computer.");

  const apply = within(row("Trust")).getByRole("button", { name: "Apply" });
  expect(apply).toBeDisabled();

  // Arrow keys move the choice through the group (and wrap): nothing is sent.
  within(trust).getByRole("radio", { name: /^Trusted$/ }).focus();
  await user.keyboard("{ArrowDown}");
  expect(within(trust).getByRole("radio", { name: /^Trusted with shell escape/ })).toBeChecked();
  await user.keyboard("{ArrowDown}{ArrowDown}");
  expect(within(trust).getByRole("radio", { name: /^Trusted$/ })).toBeChecked();
  expect(apply).toBeDisabled();
  await user.click(within(trust).getByRole("radio", { name: /^Trusted with shell escape/ }));
  expect(api.keys()).not.toContain("PATCH /projects/p1");

  await user.click(apply);
  await waitFor(() =>
    expect(api.calls.filter((c) => c.key === "PATCH /projects/p1")).toEqual([{ key: "PATCH /projects/p1", body: { trust: "trusted_shell" } }]),
  );
  await waitFor(() => expect(apply).toBeDisabled());
  expect(within(trust).getByRole("radio", { name: /^Trusted with shell escape/ })).toBeChecked();
});

test("compile menu: Compile settings opens Settings in This project scope at Compile", async () => {
  const user = userEvent.setup();
  mockApi({ ...editorRoutes(), ...routes(), "GET /projects": [project()], "GET /drafts": [] });
  render(<App />);
  await screen.findByRole("region", { name: "Editor" });

  await user.click(screen.getByRole("button", { name: "Compile options" }));
  await user.click(await screen.findByRole("menuitem", { name: /Compile settings/ }));
  expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: "This project: thesis" })).toBeChecked();
  await waitFor(() => expect(screen.getByRole("heading", { name: "Compile" })).toHaveFocus());
  expect(await screen.findByRole("group", { name: "Time limit" })).toHaveTextContent("All projects: 120 s");
});

test("settings: tabbing out of an unchanged field keeps the row's store error", async () => {
  const user = userEvent.setup();
  const settings = fakeSettings({ "compile.timeout_s": { value: 200, source: "global" } });
  mockApi(
    routes({
      ...settings,
      "PATCH /settings": () => new Response(JSON.stringify({ code: "disk_full", message: "Disk full" }), { status: 500 }),
    }),
  );
  render(<SettingsScreen scope="all" onBack={noop} />);
  const limit = await screen.findByRole("group", { name: "Time limit" });
  await user.click(within(limit).getByRole("button", { name: /^Reset/ }));
  expect(await within(limit).findByRole("alert")).toHaveTextContent("Disk full");

  // Focus the field and leave it unchanged: only a message of the field's own would go.
  await user.click(within(limit).getByRole("spinbutton"));
  await user.tab();
  expect(within(limit).getByRole("alert")).toHaveTextContent("Disk full");
});

test("settings: compile.default_engine is the engine for Automatic profiles", async () => {
  mockApi(routes());
  render(<SettingsScreen scope="all" onBack={noop} />);
  const engine = await screen.findByRole("group", { name: "Engine for Automatic profiles" });
  expect(engine).toHaveAttribute("data-setting", "compile.default_engine");
  expect(screen.queryByRole("group", { name: "Default engine" })).not.toBeInTheDocument();
});
