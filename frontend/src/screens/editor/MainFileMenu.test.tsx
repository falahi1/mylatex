import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../../api/events";
import type { ProjectOut } from "../../api/types";
import { useProjects } from "../../stores/projects";
import { mainFile, profile, project } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { fakeEvents } from "../../test/socket";
import { MainFileMenu } from "./MainFileMenu";

const thesis = mainFile({
  id: "r1",
  rel_path: "thesis.tex",
  profile_id: "pf",
  profiles: [
    profile({ id: "pf", name: "Final", engine: "xelatex", bib_mode: "always", resolved_engine: "xelatex" }),
    profile({ id: "pd", name: "Draft", bib_mode: "always", resolved_engine: "xelatex" }),
  ],
});
const slides = mainFile({
  id: "r2",
  rel_path: "slides.tex",
  profile_id: "ph",
  profiles: [profile({ id: "p0", name: "Default" }), profile({ id: "ph", name: "Handout", job_name: "handout" })],
});
const two = (over: Partial<ProjectOut> = {}) =>
  project({
    default_root: "thesis.tex",
    roots: ["slides.tex", "thesis.tex"],
    main_files: [slides, thesis],
    selected: { root_id: "r1", profile_id: "pf" },
    ...over,
  });

const FILES = ["thesis.tex", "slides.tex", "figures/plot.tex", "refs.bib", "notes.tex"];

function show(p: ProjectOut = two(), routes: Record<string, unknown> = {}, files = FILES) {
  const api = mockApi({
    "GET /projects/p1/analysis/roots": [
      { rel_path: "thesis.tex", score: 9, reasons: [] },
      { rel_path: "figures/plot.tex", score: 2, reasons: [] },
    ],
    "PATCH /projects/p1": p,
    ...routes,
  });
  useProjects.setState({ projects: [p], current: "p1", loaded: true });
  const onAttempt = vi.fn((w: Promise<unknown>) => void w.catch(() => {}));
  render(<MainFileMenu project={useProjects.getState().projects[0]} files={files} onAttempt={onAttempt} />);
  return { api, onAttempt };
}

/** The component re-reads the project from the store, as the top bar passes it. */
function Live({ files = FILES }: { files?: string[] }) {
  const p = useProjects((s) => s.projects[0]);
  return <MainFileMenu project={p} files={files} onAttempt={(w) => void w.catch(() => {})} />;
}

const trigger = () => screen.getByRole("button", { name: /^Main file and profile/ });
const openMenu = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(trigger());
  return screen.findByRole("menu");
};

beforeEach(() => {
  useProjects.setState({ projects: [], current: null });
});
afterEach(() => {
  events.disconnect();
  vi.unstubAllGlobals();
});

test("main file menu: the trigger names the pair; the menu lists main files, profiles and engine summaries", async () => {
  const user = userEvent.setup();
  show();
  expect(trigger()).toHaveAccessibleName("Main file and profile: thesis.tex › Final");
  expect(trigger()).toHaveTextContent("thesis.tex›Final");
  const menu = await openMenu(user);
  await within(menu).findByRole("menuitem", { name: "figures/plot.tex" }); // read when the menu opens
  const names = within(menu).getAllByRole("menuitem").map((m) => m.textContent);
  expect(names).toEqual([
    "slides.tex",
    "DefaultpdfLaTeX",
    "HandoutpdfLaTeX · job handout",
    "thesis.tex",
    "FinalXeLaTeX · Bibliography always",
    "DraftXeLaTeX · Bibliography always",
    "figures/plot.tex",
    "Edit profiles…",
    "Add main file…",
  ]);
  // Only the selected profile carries the check.
  expect(within(menu).getByRole("menuitem", { name: /^Final/ }).querySelector("svg")).not.toBeNull();
  expect(within(menu).getByRole("menuitem", { name: /^Draft/ }).querySelector("svg")).toBeNull();
  expect(within(menu).getByRole("menuitem", { name: /^Handout/ }).querySelector("svg")).toBeNull();
});

test("main file menu: a profile click selects it; a main file's name selects its last profile", async () => {
  const user = userEvent.setup();
  const { api } = show();
  await openMenu(user);
  await user.click(screen.getByRole("menuitem", { name: /^Draft/ }));
  await waitFor(() => expect(api.calls.find((c) => c.key === "PATCH /projects/p1")?.body).toEqual({ selected_profile_id: "pd" }));

  await openMenu(user);
  await user.click(screen.getByRole("menuitem", { name: "slides.tex" }));
  await waitFor(() =>
    expect(api.calls.filter((c) => c.key === "PATCH /projects/p1").map((c) => c.body)).toEqual([
      { selected_profile_id: "pd" },
      { selected_profile_id: "ph" },
    ]),
  );
});

test("main file menu: Other documents found lists detected files that aren't main files, at most 8; a click adds and selects", async () => {
  const user = userEvent.setup();
  const many = Array.from({ length: 10 }, (_, i) => ({ rel_path: `extra/doc${i}.tex`, score: 1, reasons: [] }));
  const { api } = show(two(), {
    "GET /projects/p1/analysis/roots": [{ rel_path: "thesis.tex", score: 9, reasons: [] }, ...many],
  });
  const menu = await openMenu(user);
  expect(await within(menu).findByText("Other documents found")).toBeInTheDocument();
  const found = within(menu).getAllByRole("menuitem").filter((m) => m.textContent?.startsWith("extra/"));
  expect(found.map((m) => m.textContent)).toEqual(many.slice(0, 8).map((c) => c.rel_path));
  expect(within(menu).queryByRole("menuitem", { name: /^thesis\.tex/ })).toBeInTheDocument(); // once, as a main file
  expect(within(menu).getAllByRole("menuitem", { name: /^thesis\.tex/ })).toHaveLength(1);

  await user.click(screen.getByRole("menuitem", { name: "extra/doc3.tex" }));
  await waitFor(() =>
    expect(api.calls.find((c) => c.key === "PATCH /projects/p1")?.body).toEqual({ default_root: "extra/doc3.tex" }),
  );
});

test("main file menu: the detected files are read again each time the menu opens", async () => {
  const user = userEvent.setup();
  const { api } = show();
  await openMenu(user);
  await user.keyboard("{Escape}");
  await openMenu(user);
  await waitFor(() => expect(api.keys().filter((k) => k === "GET /projects/p1/analysis/roots")).toHaveLength(2));
});

test("main file menu: Add main file… opens the picker over .tex files that aren't main files; the pick is added and selected", async () => {
  const user = userEvent.setup();
  const { api } = show();
  await openMenu(user);
  await user.click(screen.getByRole("menuitem", { name: "Add main file…" }));
  const picker = await screen.findByRole("dialog", { name: "Add main file" });
  expect(within(picker).getAllByRole("option").map((o) => o.textContent)).toEqual(["figures/plot.tex", "notes.tex"]);
  await user.click(within(picker).getByRole("option", { name: "notes.tex" }));
  await waitFor(() => expect(api.calls.find((c) => c.key === "PATCH /projects/p1")?.body).toEqual({ default_root: "notes.tex" }));
  expect(screen.queryByRole("dialog", { name: "Add main file" })).not.toBeInTheDocument();
});

test("main file menu: a missing main file says so and offers Remove", async () => {
  const user = userEvent.setup();
  const p = two({ main_files: [{ ...slides, missing: true }, thesis] });
  const { api } = show(p, { "DELETE /projects/p1/roots/r2": undefined, "GET /projects/p1": p });
  const menu = await openMenu(user);
  expect(within(menu).getByRole("menuitem", { name: /^slides\.tex/ })).toHaveTextContent("slides.texmissing");
  expect(within(menu).queryByRole("menuitem", { name: /^Handout/ })).not.toBeInTheDocument();
  await user.click(within(menu).getByRole("menuitem", { name: "Remove slides.tex" }));
  await waitFor(() => expect(api.keys()).toContain("DELETE /projects/p1/roots/r2"));
});

test("main file menu: below 1180 px only the profile name shows; the tooltip names the main file", async () => {
  show();
  expect(trigger()).toHaveAttribute("title", "Main file: thesis.tex · Profile: Final");
  expect(trigger().querySelector("[data-main-part]")).toHaveTextContent("thesis.tex");
  const fsName = "node:fs";
  const fs = (await import(/* @vite-ignore */ fsName)) as { readFileSync: (p: string, enc: string) => string };
  const css = fs.readFileSync("src/screens/editor/TopBar.module.css", "utf8");
  expect(css).toMatch(/@container \(max-width: 1180px\)\s*\{[^@]*\[data-main-part\]\s*\{\s*display:\s*none/);
});

test("main file menu: no main file yet says so and still offers Add main file…", async () => {
  const user = userEvent.setup();
  show(project({ default_root: null, roots: [], main_files: [], selected: null }));
  expect(trigger()).toHaveAccessibleName("Main file and profile: none");
  const menu = await openMenu(user);
  expect(within(menu).getByText("No main file yet")).toBeInTheDocument();
  expect(within(menu).queryByRole("menuitem", { name: "Edit profiles…" })).not.toBeInTheDocument();
  expect(within(menu).getByRole("menuitem", { name: "Add main file…" })).toBeInTheDocument();
});

test("main file menu: Edit profiles… opens the dialog for the selected main file", async () => {
  const user = userEvent.setup();
  show();
  await openMenu(user);
  await user.click(screen.getByRole("menuitem", { name: "Edit profiles…" }));
  expect(await screen.findByRole("dialog", { name: "Profiles of thesis.tex" })).toBeInTheDocument();
});

test("main file menu: projects.changed with kind main_files refreshes the project and the menu", async () => {
  const user = userEvent.setup();
  const before = two();
  const after = two({
    main_files: [slides, { ...thesis, profiles: [...thesis.profiles, profile({ id: "pn", name: "Print", resolved_engine: "lualatex" })] }],
  });
  const api = mockApi({ "GET /projects/p1/analysis/roots": [], "GET /projects/p1": after });
  useProjects.setState({ projects: [before], current: "p1", loaded: true });
  render(<Live />);
  const { emit } = fakeEvents();
  act(() => emit("projects.changed", { project_id: "p1", kind: "main_files" }));
  await waitFor(() => expect(api.keys()).toContain("GET /projects/p1"));
  const menu = await openMenu(user);
  expect(within(menu).getByRole("menuitem", { name: /^Print/ })).toHaveTextContent("PrintLuaLaTeX");
});

test("main file menu: a main file deleted by another program shows as missing after file.tree_changed", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "GET /projects/p1/analysis/roots": [], "GET /projects/p1": two({ main_files: [{ ...slides, missing: true }, thesis] }) });
  useProjects.setState({ projects: [two()], current: "p1", loaded: true });
  render(<Live />);
  const { emit } = fakeEvents();
  act(() => emit("file.tree_changed", { project_id: "p1" }));
  await waitFor(() => expect(api.keys()).toContain("GET /projects/p1"));
  const menu = await openMenu(user);
  expect(within(menu).getByRole("menuitem", { name: /^slides\.tex/ })).toHaveTextContent("slides.texmissing");
});
