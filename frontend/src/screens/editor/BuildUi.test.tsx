import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { compileProject, stopBuild, useBuild } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { useSession } from "../../stores/session";
import { renderEditor } from "../../test/editor";
import { mainFile, profile, project } from "../../test/fixtures";

const wired = { onCompile: compileProject, onStop: stopBuild };
const COMPILE = /^Compile(?! options)/;
const finished = (over: object = {}) => ({ at: "2026-11-08T14:09:00", durationMs: 3100, errors: 0, warnings: 0, ...over });
const statusBar = () => screen.getByRole("contentinfo");
const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const panel = () => screen.getByRole("region", { name: "Problems and build output" });

beforeEach(() => {
  useBuild.getState().leave();
});
afterEach(() => {
  useBuild.getState().leave();
  useConnection.getState().reportSuccess();
  vi.unstubAllGlobals();
});

async function open(opts: Parameters<typeof renderEditor>[0] = {}) {
  const r = renderEditor({ ...opts, commands: { ...wired, ...opts.commands } });
  await screen.findByRole("region", { name: "Editor" });
  await act(async () => {});
  return r;
}
const set = (s: Partial<ReturnType<typeof useBuild.getState>>) => act(() => useBuild.setState(s));

test("build ui: states never, building, built, failed show the 6.5 copy in top bar and status bar", async () => {
  await open();
  expect(screen.getByRole("button", { name: COMPILE })).toBeInTheDocument();
  expect(statusBar()).toHaveTextContent("Not built yet");

  const pass = { tool: "pdflatex", n: 2 };
  set({ state: "building", buildId: "b1", startedAt: Date.now(), pass, running: { buildId: "b1", pair: null, pass, startedAt: Date.now() } });
  expect(screen.getAllByRole("button", { name: /^Stop/ })[0]).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: COMPILE })).not.toBeInTheDocument();
  expect(screen.getByText("pdfLaTeX · pass 2")).toBeInTheDocument();
  expect(statusBar()).toHaveTextContent(/Building · pdfLaTeX pass 2 · \d+ s · Stop/);
  expect(document.querySelector("[data-progress]")).not.toBeNull();

  const at = "2026-11-08T14:09:00";
  set({ state: "built", pass: null, startedAt: null, running: null, finished: finished({ at, pages: 42 }) });
  expect(document.querySelector("[data-progress]")).toBeNull();
  expect(statusBar()).toHaveTextContent(`Built at ${clock(at)} in 3.1 s · 42 pages`);

  set({ state: "failed", finished: finished({ at, durationMs: 2400, errors: 1 }) });
  expect(statusBar()).toHaveTextContent(`Failed at ${clock(at)} in 2.4 s · 1 error`);
  expect(screen.getByRole("button", { name: COMPILE })).toBeInTheDocument();
});

test("build ui: Stop sends cancel; Ctrl+Shift+. does too", async () => {
  const user = userEvent.setup();
  const { api } = await open({ routes: { "POST /builds/b1/cancel": undefined } });
  set({ state: "building", buildId: "b1", startedAt: Date.now(), running: { buildId: "b1", pair: null, pass: null, startedAt: Date.now() } });
  const cancels = () => api.keys().filter((k) => k === "POST /builds/b1/cancel").length;
  await user.click(screen.getAllByRole("button", { name: /^Stop/ })[0]);
  await waitFor(() => expect(cancels()).toBe(1));
  await user.keyboard("{Control>}{Shift>}>{/Shift}{/Control}");
  await waitFor(() => expect(cancels()).toBe(2));
});

test("build ui: Clean build calls clean, and reports a refusal while building", async () => {
  const user = userEvent.setup();
  const { api } = await open({ routes: { "POST /projects/p1/clean": undefined } });
  const clean = async () => {
    await user.click(screen.getByRole("button", { name: "Compile options" }));
    await user.click(await screen.findByRole("menuitem", { name: /Clean build/ }));
  };
  await clean();
  await waitFor(() => expect(api.keys()).toContain("POST /projects/p1/clean"));

  // While a build runs the Compile button is gone; the store still refuses with the spec copy.
  set({ state: "building", buildId: "b1", running: { buildId: "b1", pair: null, pass: null, startedAt: Date.now() } });
  await expect(useBuild.getState().clean()).rejects.toThrow("Stop the build first, then clean.");
});

test("build ui: the menu shows the refusal when the server answers conflict", async () => {
  const user = userEvent.setup();
  await open({
    routes: { "POST /projects/p1/clean": () => new Response(JSON.stringify({ code: "conflict", message: "busy" }), { status: 409 }) },
  });
  await user.click(screen.getByRole("button", { name: "Compile options" }));
  await user.click(await screen.findByRole("menuitem", { name: /Clean build/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Stop the build first, then clean.");
});

test("build ui: Compile is disabled with an explanation while the app is down", async () => {
  await open();
  act(() => useConnection.setState({ state: "down" }));
  const compile = screen.getByRole("button", { name: COMPILE });
  expect(compile).toBeDisabled();
  expect(compile).toHaveAttribute("title", "Saving and compiling are paused while the app reconnects.");
});

test("top bar: Compile options is disabled with the paused tooltip while disconnected", async () => {
  await open();
  act(() => useConnection.setState({ state: "down" }));
  const options = screen.getByRole("button", { name: "Compile options" });
  expect(options).toBeDisabled();
  expect(options).toHaveAttribute("title", "Saving and compiling are paused while the app reconnects.");
});

test("build ui: the bottom panel opens to about 6 rows on failure unless resized by the user", async () => {
  await open();
  expect(panel()).toHaveStyle({ height: "104px" });
  set({ state: "building", buildId: "b1" });
  expect(screen.getByRole("tab", { name: "Build log" })).toHaveAttribute("aria-selected", "true");
  set({ state: "failed", finished: finished({ errors: 1 }) });
  expect(panel()).toHaveStyle({ height: "196px" });
  expect(screen.getByRole("tab", { name: "Problems" })).toHaveAttribute("aria-selected", "true");
});

test("build ui: a panel the user has sized keeps its size on failure", async () => {
  await open({
    routes: {
      "GET /session": {
        session: {
          windows: [
            {
              project_id: "p1",
              tabs: [],
              active_tab: null,
              layout: { tree_px: 260, tree_visible: true, pdf_px: 500, bottom_px: 140, bottom_visible: true, bottom_user_set: true },
            },
          ],
        },
      },
    },
  });
  await waitFor(() => expect(panel()).toHaveStyle({ height: "140px" }));
  set({ state: "building", buildId: "b1" });
  set({ state: "failed", finished: finished({ errors: 1 }) });
  expect(panel()).toHaveStyle({ height: "140px" });
  expect(useSession.getState().windows.find((w) => w.project_id === "p1")?.layout?.bottom_px).toBe(140);
});

test("build ui: a compile failure shows its message in a banner", async () => {
  await open();
  set({ notice: "The file is locked by another program." });
  expect(within(screen.getByRole("alert")).getByText("The file is locked by another program.")).toBeInTheDocument();
});

test("top bar: one Main file › Profile control and no Engine menu; the status bar shows the profile's engine", async () => {
  const p = project({
    main_files: [mainFile({ profiles: [profile({ id: "pr1", name: "Final", engine: "auto", resolved_engine: "lualatex" })] })],
  });
  await open({ project: p });
  expect(screen.getByRole("button", { name: "Main file and profile: main.tex › Final" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Engine/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Main file:/ })).not.toBeInTheDocument();
  expect(statusBar()).toHaveTextContent("LuaLaTeX");
});

test("top bar: Compile builds the selected profile", async () => {
  const user = userEvent.setup();
  const p = project({ selected: { root_id: "r1", profile_id: "pr1" } });
  const { api } = await open({ project: p, routes: { "POST /projects/p1/builds": { build_id: "b9" } } });
  await user.click(screen.getByRole("button", { name: COMPILE }));
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "POST /projects/p1/builds")?.body).toEqual({ profile_id: "pr1" }),
  );
});

test("build ui: a build of another main file or profile shows as building, with its name, and Stop cancels it", async () => {
  const user = userEvent.setup();
  const p = project({
    main_files: [
      mainFile(),
      mainFile({ id: "r2", rel_path: "slides.tex", profile_id: "pa", profiles: [profile({ id: "pa", name: "Default" }), profile({ id: "pb", name: "Handout" })] }),
    ],
  });
  const { api } = await open({ project: p, routes: { "POST /builds/b7/cancel": undefined } });
  const pass = { tool: "pdflatex", n: 1 };
  set({ running: { buildId: "b7", pair: { rootId: "r2", profileId: "pb" }, pass, startedAt: Date.now() } });
  expect(screen.queryByRole("button", { name: COMPILE })).not.toBeInTheDocument();
  expect(screen.getByText("Building slides.tex (Handout)…")).toBeInTheDocument();
  expect(statusBar()).toHaveTextContent(/Building slides\.tex \(Handout\) · pdfLaTeX pass 1 · \d+ s · Stop/);
  expect(document.querySelector("[data-progress]")).not.toBeNull();
  await user.click(screen.getAllByRole("button", { name: /^Stop/ })[0]);
  await waitFor(() => expect(api.keys()).toContain("POST /builds/b7/cancel"));
});
