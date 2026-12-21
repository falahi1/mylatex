import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import type { Problem } from "../../api/types";
import { stepProblem, useProblemsUi } from "../../problems";
import { compileProject, useBuild } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { openFile, useEditor } from "../../stores/editor";
import { renderEditor } from "../../test/editor";
import { mainFile, profile, project } from "../../test/fixtures";
import { Notices, useNotices } from "../Notices";
import { render } from "@testing-library/react";
import { markersOf } from "./latex";

const file = (path: string, content: string, hash = "h") => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });
const prob = (over: Partial<Problem> = {}): Problem => ({
  severity: "error",
  category: "latex_error",
  file: "main.tex",
  line: 3,
  message: "Undefined control sequence.",
  raw_excerpt: "! Undefined control sequence.\nl.3 \\foo",
  detail: null,
  ...over,
});
const finished = (over: object = {}) => ({ at: "2026-11-08T14:09:00", durationMs: 3100, errors: 0, warnings: 0, ...over });
const wired = { onCompile: compileProject, onOpenFile: openFile, onNextProblem: () => stepProblem(1), onPreviousProblem: () => stepProblem(-1) };
const TEXT = "one\ntwo\nthree\nfour\nfive\n";
const routes = {
  "GET /projects/p1/file?path=main.tex": file("main.tex", TEXT),
  "GET /projects/p1/file?path=chapters/intro.tex": file("chapters/intro.tex", TEXT),
  "GET /projects/p1/file?path=refs.bib": file("refs.bib", "@book{}\n"),
};
const set = (s: Partial<ReturnType<typeof useBuild.getState>>) => act(() => useBuild.setState(s));
const list = () => screen.getByRole("list", { name: "Problems" });
const editorView = () => EditorView.findFromDOM(document.querySelector(".cm-editor") as HTMLElement)!;

beforeEach(() => {
  useBuild.getState().leave();
  useProblemsUi.setState({ filters: { error: true, warning: true, info: false }, current: null });
});
afterEach(() => {
  useBuild.getState().leave();
  useConnection.getState().reportSuccess();
  vi.unstubAllGlobals();
});

async function open(opts: Parameters<typeof renderEditor>[0] = {}) {
  const r = renderEditor({ ...opts, routes: { ...routes, ...opts.routes }, commands: { ...wired, ...opts.commands } });
  await screen.findByRole("region", { name: "Editor" });
  await act(async () => {});
  return r;
}
const failed = (problems: Problem[]) => set({ state: "failed", buildId: "b1", finished: finished({ errors: 1 }), problems });

test("problems: grouped by file, typesetting last and collapsed with its count", async () => {
  await open();
  failed([
    prob({ file: "chapters/intro.tex", line: 8, message: "Missing $ inserted." }),
    prob({ file: "main.tex", line: 3 }),
    prob({ severity: "warning", category: "overfull", file: "main.tex", line: 40, message: "Overfull \\hbox (3pt too wide)" }),
  ]);
  const groups = within(list()).getAllByRole("listitem", { name: "" }).filter((li) => li.parentElement === list());
  expect(groups.map((g) => g.textContent)).toEqual([
    expect.stringMatching(/^chapters\/intro\.tex1/),
    expect.stringMatching(/^main\.tex1/),
    expect.stringMatching(/^Typesetting · 1/),
  ]);
  expect(screen.getByRole("button", { name: /Typesetting · 1/ })).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText(/Overfull/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Typesetting · 1/ }));
  expect(screen.getByText(/Overfull/)).toBeInTheDocument();
});

// Rendering 500 rows is inherently heavy in a test: React's development build records a debug task for every
// element (about 0.3 s of the 0.65 s "Show all" render alone), and a loaded full-suite run is about three times
// slower. The queries after the rows appear are kept cheap (no role queries over hundreds of rows), and the test
// gets its own time limit.
test("problems: 500 overfull warnings render one collapsed group, not 500 rows", { timeout: 20_000 }, async () => {
  await open();
  set({
    state: "built",
    buildId: "b1",
    finished: finished({ warnings: 500 }),
    problems: Array.from({ length: 500 }, (_, i) => prob({ severity: "warning", category: "overfull", line: i + 1, message: `Overfull box ${i}` })),
  });
  expect(screen.getByRole("button", { name: "Typesetting · 500" })).toBeInTheDocument();
  expect(within(list()).queryAllByRole("button", { name: /Overfull box/ })).toHaveLength(0);
  expect(document.querySelectorAll("li li")).toHaveLength(0);
  // A clean build still says so above the group.
  expect(screen.getByText(/^No errors or warnings · built at \d\d:\d\d in 3\.1 s$/)).toBeInTheDocument();
  // Opened, it lists the first 100 and offers the rest.
  await userEvent.click(screen.getByRole("button", { name: "Typesetting · 500" }));
  expect(document.querySelectorAll("li li")).toHaveLength(100);
  const showAll = screen.getByText("Show all 500");
  expect(showAll).toHaveRole("button");
  await userEvent.click(showAll);
  expect(document.querySelectorAll("li li")).toHaveLength(500);
});

test("problems: filters with counts; info off by default", async () => {
  const user = userEvent.setup();
  await open();
  failed([
    prob({ message: "an error" }),
    prob({ severity: "warning", category: "latex_warning", message: "a warning", line: 4 }),
    prob({ severity: "warning", category: "latex_warning", message: "another warning", line: 5 }),
    prob({ severity: "info", category: "latexmkrc_not_run", file: "latexmkrc", line: null, message: "an info" }),
  ]);
  const errors = screen.getByRole("button", { name: "Errors 1" });
  const warnings = screen.getByRole("button", { name: "Warnings 2" });
  const info = screen.getByRole("button", { name: "Info 1" });
  expect([errors, warnings, info].map((b) => b.getAttribute("aria-pressed"))).toEqual(["true", "true", "false"]);
  expect(screen.queryByText("an info")).not.toBeInTheDocument();
  await user.click(info);
  expect(screen.getByText("an info")).toBeInTheDocument();
  await user.click(warnings);
  expect(screen.queryByText("a warning")).not.toBeInTheDocument();
  expect(within(list()).getByText("an error")).toBeInTheDocument();
});

test("problems: row shows only the line inside its file group; long messages ellipsised with the full text in title", async () => {
  await open();
  const long = "Package hyperref Warning: Token not allowed in a PDF string (Unicode): removing math shift ".repeat(3).trim();
  failed([prob({ file: "main.tex", line: 12, message: long })]);
  const row = within(list()).getByRole("button", { name: /12/ });
  expect(row).not.toHaveTextContent("main.tex");
  expect(within(row).getByText(long)).toHaveAttribute("title", long);
  expect(within(row).getByRole("img", { name: "Error" })).toBeInTheDocument();
});

test("problems: actions only for the 6.6 categories", async () => {
  const user = userEvent.setup();
  const { api } = await open({ routes: { "POST /tex/packages/install": { path: "natbib.sty" } } });
  failed([
    prob({ category: "missing_package", file: "main.tex", line: 2, message: "File natbib.sty not found", detail: { file: "natbib.sty" } }),
    prob({ category: "undefined_citation", severity: "warning", file: null, line: null, message: "No entry for x", raw_excerpt: "" }),
    prob({ category: "latexmkrc_not_run", severity: "info", file: "latexmkrc", line: null, message: "latexmkrc not run", raw_excerpt: "" }),
    prob({ category: "latex_error", line: 9, message: "plain error" }),
  ]);
  await user.click(screen.getByRole("button", { name: "Info 1" }));
  expect(within(list()).getAllByRole("button", { name: /^(Install|Open |Review|Retry|Refresh)/ }).map((b) => b.textContent)).toEqual([
    "Install",
    "Open refs.bib",
    "Review and trust…",
  ]);

  // Install asks first, then installs and compiles again.
  await user.click(screen.getByRole("button", { name: "Install" }));
  const dialog = screen.getByRole("dialog", { name: "Install the package that provides natbib.sty?" });
  expect(api.keys()).not.toContain("POST /tex/packages/install");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(api.keys()).not.toContain("POST /tex/packages/install");
  await user.click(screen.getByRole("button", { name: "Install" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install" }));
  await waitFor(() => expect(api.keys()).toContain("POST /tex/packages/install"));
  expect(api.calls.find((c) => c.key === "POST /tex/packages/install")?.body).toEqual({ file: "natbib.sty" });
  await waitFor(() => expect(api.keys()).toContain("POST /projects/p1/builds"));

  // The citation action opens the only .bib file.
  await user.click(screen.getByRole("button", { name: "Open refs.bib" }));
  await waitFor(() => expect(useEditor.getState().active).toBe("refs.bib"));

  // Trust opens the trust dialog.
  await user.click(screen.getByRole("button", { name: "Review and trust…" }));
  expect(screen.getByRole("dialog", { name: "Trust this project?" })).toBeInTheDocument();
});

test("problems: a failed install shows an error notice and does not compile", async () => {
  const user = userEvent.setup();
  const { api } = await open({
    routes: { "POST /tex/packages/install": () => new Response(JSON.stringify({ code: "tool_failed", message: "MiKTeX said no" }), { status: 500 }) },
  });
  failed([prob({ category: "missing_package", detail: { file: "natbib.sty" } })]);
  await user.click(screen.getByRole("button", { name: "Install" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/natbib\.sty.*MiKTeX said no/);
  expect(api.keys()).not.toContain("POST /projects/p1/builds");
});

test("problems: while a package installs, the dialog can't be closed and says it is installing", async () => {
  const user = userEvent.setup();
  let finish: (r: unknown) => void = () => {};
  const pending = new Promise<unknown>((resolve) => (finish = resolve));
  const { api } = await open({ routes: { "POST /tex/packages/install": () => pending } });
  failed([prob({ category: "missing_package", detail: { file: "natbib.sty" } })]);
  await user.click(screen.getByRole("button", { name: "Install" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install" }));

  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Installing natbib.sty…, this can take a minute")).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(dialog.contains(document.activeElement)).toBe(true);
  await user.tab();
  expect(dialog.contains(document.activeElement)).toBe(true);

  await act(async () => finish({ path: "natbib.sty" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await waitFor(() => expect(api.keys()).toContain("POST /projects/p1/builds"));
});

test("problems: several .bib files give a list; Retry compiles again", async () => {
  const user = userEvent.setup();
  const { api } = await open({
    routes: {
      "GET /projects/p1/tree": {
        root: {
          name: "thesis", path: "", kind: "dir", file_class: null, size: null, unreadable: false,
          children: ["main.tex", "refs.bib", "more.bib"].map((p) => ({ name: p, path: p, kind: "file", file_class: "source", size: 1, children: null, unreadable: false })),
        },
        truncated: false,
        conflict_copies: [],
      },
      "GET /projects/p1/file?path=more.bib": file("more.bib", "@book{}\n"),
    },
  });
  failed([
    prob({ category: "missing_bib", file: "main.tex", line: null, message: "Bibliography file not found", raw_excerpt: "" }),
    prob({ category: "locked_output", file: null, line: null, message: "main.pdf is open in another program", raw_excerpt: "" }),
  ]);
  await user.click(await screen.findByRole("button", { name: "Open .bib file" }));
  await user.click(screen.getByRole("menuitem", { name: "more.bib" }));
  await waitFor(() => expect(useEditor.getState().active).toBe("more.bib"));
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(api.keys()).toContain("POST /projects/p1/builds"));
});

test("problems: a problem in a generated file has no jump and shows its log lines", async () => {
  await open();
  failed([prob({ file: null, line: null, message: "Missing number in main.aux", raw_excerpt: "! Missing number.\nl.4 (main.aux" })]);
  expect(within(list()).queryByRole("button", { name: /Missing number/ })).not.toBeInTheDocument();
  expect(screen.getByText(/l\.4 \(main\.aux/)).toBeVisible();
  const chevron = screen.getByRole("button", { name: "Hide log lines" });
  expect(chevron).toHaveAttribute("aria-expanded", "true");
  await userEvent.click(chevron);
  expect(screen.queryByText(/l\.4 \(main\.aux/)).not.toBeInTheDocument();
});

test("problems: the chevron is a button that expands the raw log lines", async () => {
  await open();
  failed([prob()]);
  const chevron = screen.getByRole("button", { name: "Show log lines" });
  expect(chevron).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText(/l\.3/)).not.toBeInTheDocument();
  await userEvent.click(chevron);
  expect(screen.getByText(/l\.3 \\foo/)).toBeInTheDocument();
});

test("problems: Enter and click jump to file and line; F8 and Shift+F8 cycle", async () => {
  const user = userEvent.setup();
  await open();
  failed([
    prob({ file: "main.tex", line: 2, message: "first error" }),
    prob({ file: "chapters/intro.tex", line: 4, message: "second error" }),
    prob({ severity: "warning", category: "latex_warning", file: "main.tex", line: 5, message: "a warning" }),
  ]);
  const row = within(list()).getByRole("button", { name: /first error/ });
  row.focus();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(useEditor.getState().active).toBe("main.tex"));
  await waitFor(() => expect(editorView().state.doc.lineAt(editorView().state.selection.main.head).number).toBe(2));
  expect(editorView().hasFocus).toBe(true);

  await user.click(within(list()).getByRole("button", { name: /second error/ }));
  await waitFor(() => expect(useEditor.getState().active).toBe("chapters/intro.tex"));
  await waitFor(() => expect(editorView().state.doc.lineAt(editorView().state.selection.main.head).number).toBe(4));

  // Errors first: after the second error comes the warning, then back to the first error.
  const at = () => `${useEditor.getState().active}:${useEditor.getState().tabs.find((t) => t.path === useEditor.getState().active)?.cursor.line}`;
  await user.keyboard("{F8}");
  await waitFor(() => expect(at()).toBe("main.tex:5"));
  await user.keyboard("{F8}");
  await waitFor(() => expect(at()).toBe("main.tex:2"));
  await user.keyboard("{Shift>}{F8}{/Shift}");
  await waitFor(() => expect(at()).toBe("main.tex:5"));
});

test("problems: empty states copy", async () => {
  await open();
  expect(screen.getByText("No builds yet. Press Ctrl+Enter to compile main.tex.")).toBeInTheDocument();
  set({ state: "built", buildId: "b1", finished: finished(), problems: [] });
  expect(screen.getByText(/^No errors or warnings · built at \d\d:\d\d in 3\.1 s$/)).toBeInTheDocument();
});

test("markers: set from the latest build for open files, cleared on the next build start", async () => {
  const user = userEvent.setup();
  await open();
  await user.click(await screen.findByRole("treeitem", { name: /^main\.tex/ }));
  await waitFor(() => expect(useEditor.getState().active).toBe("main.tex"));
  failed([
    prob({ file: "Main.tex", line: 2, message: "bad two" }),
    prob({ severity: "warning", category: "latex_warning", file: "main.tex", line: 4, message: "careful" }),
    prob({ file: "chapters/intro.tex", line: 1, message: "not open" }),
  ]);
  await waitFor(() => expect(markersOf(editorView().state)).toEqual([
    { line: 2, severity: "error", message: "bad two" },
    { line: 4, severity: "warning", message: "careful" },
  ]));
  // A new build clears them until its problems arrive.
  set({ state: "building", problems: [] });
  await waitFor(() => expect(markersOf(editorView().state)).toEqual([]));
});

test("problems: a problem reported as Main.tex jumps to the main.tex tab", async () => {
  const user = userEvent.setup();
  await open();
  await user.click(await screen.findByRole("treeitem", { name: /^main\.tex/ }));
  await waitFor(() => expect(useEditor.getState().active).toBe("main.tex"));
  failed([prob({ file: "Main.tex", line: 3, message: "cased" })]);
  await user.click(within(list()).getByRole("button", { name: /cased/ }));
  await waitFor(() => expect(editorView().state.doc.lineAt(editorView().state.selection.main.head).number).toBe(3));
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["main.tex"]);
  // Not open yet: the tree's spelling is what opens.
  failed([prob({ file: "Chapters/Intro.tex", line: 2, message: "tree case" })]);
  await user.click(within(list()).getByRole("button", { name: /tree case/ }));
  await waitFor(() => expect(useEditor.getState().active).toBe("chapters/intro.tex"));
});

test("problems: a problem in a package file outside the project has no jump and is skipped by F8", async () => {
  const user = userEvent.setup();
  await open();
  failed([
    prob({ file: "C:/Users/a/AppData/MiKTeX/tex/latex/foo/foo.sty", line: 10, message: "inside foo" }),
    prob({ file: "../shared/x.cls", line: 2, message: "inside x" }),
    prob({ file: "main.tex", line: 4, message: "mine" }),
  ]);
  expect(within(list()).queryByRole("button", { name: /inside/ })).not.toBeInTheDocument();
  expect(within(list()).getByText("inside foo")).toBeInTheDocument();
  await user.keyboard("{F8}");
  await waitFor(() => expect(useEditor.getState().active).toBe("main.tex"));
  await user.keyboard("{F8}");
  await waitFor(() => expect(editorView().state.doc.lineAt(editorView().state.selection.main.head).number).toBe(4));
  expect(useEditor.getState().tabs).toHaveLength(1);
});

test("problems: a failed build with no problems says so and offers the Build log", async () => {
  const user = userEvent.setup();
  await open();
  set({ state: "failed", buildId: "b1", finished: finished(), problems: [] });
  expect(screen.getByText(/The build failed without a specific problem\. See the Build log\./)).toBeInTheDocument();
  expect(screen.queryByText(/Turn a filter back on/)).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show Build log" }));
  expect(screen.getByRole("tab", { name: "Build log" })).toHaveAttribute("aria-selected", "true");
  // Problems hidden by a filter keep the filter hint.
  await user.click(screen.getByRole("tab", { name: "Problems" }));
  failed([prob({ severity: "info" })]);
  expect(screen.getByText(/Turn a filter back on/)).toBeInTheDocument();
});

// Spec 3.3 / 3.4: explanations and the actions the backend sends with a problem.
const fontspec = prob({
  category: "engine_unsupported",
  line: 1,
  message: "The fontspec package requires either XeTeX or LuaTeX.",
  raw_excerpt: "! Fatal Package fontspec Error: The fontspec package requires either XeTeX or LuaTeX.",
  detail: { package: "fontspec" },
  explanation: { id: "engine_unsupported", text: "This document loads system fonts, which pdfLaTeX can't do." },
  actions: [
    { kind: "use_engine", engine: "xelatex" },
    { kind: "use_engine", engine: "lualatex" },
  ],
});
const twoProfiles = () =>
  project({
    main_files: [mainFile({ profiles: [profile({ name: "Final" }), profile({ id: "pr2", name: "Draft", engine: "pdflatex" })] })],
    selected: { root_id: "r1", profile_id: "pr1" },
  });
const bodies = (api: { calls: { key: string; body: unknown }[] }, key: string) => api.calls.filter((c) => c.key === key).map((c) => c.body);

test("problems: the explanation shows under the message; the log lines keep their toggle; others look as before", async () => {
  const user = userEvent.setup();
  await open();
  failed([fontspec, prob({ line: 7, message: "Plain one." })]);
  const rows = within(list()).getAllByRole("listitem").filter((li) => li.parentElement?.parentElement?.parentElement === list());
  expect(rows).toHaveLength(2);
  const explanation = within(rows[0]).getByText("This document loads system fonts, which pdfLaTeX can't do.");
  expect(explanation.className).toMatch(/explanation/);
  expect(rows[0].textContent?.indexOf("requires either XeTeX")).toBeLessThan(rows[0].textContent!.indexOf("This document loads"));
  expect(within(rows[0]).queryByText(/Fatal Package fontspec/)).not.toBeInTheDocument();
  await user.click(within(rows[0]).getByRole("button", { name: "Show log lines" }));
  expect(within(rows[0]).getByText(/Fatal Package fontspec/)).toBeInTheDocument();
  expect(rows[1].querySelector("[class*=explanation]")).toBeNull();
  expect(within(rows[1]).queryByRole("button", { name: /^Use / })).not.toBeInTheDocument();
});

test("problems: Use XeLaTeX fixes the build's profile, compiles, and offers Undo, which puts the old engine back without compiling", async () => {
  const user = userEvent.setup();
  const { api } = await open({
    project: twoProfiles(),
    routes: {
      "PATCH /profiles/pr1": profile({ name: "Final", engine: "xelatex" }),
      "POST /projects/p1/builds": { build_id: "b2" },
      "GET /projects/p1": twoProfiles(),
    },
  });
  render(<Notices />);
  useNotices.setState({ items: [] });
  failed([fontspec]);
  set({ pair: { rootId: "r1", profileId: "pr1" } });
  expect(within(list()).getAllByRole("button", { name: /^Use / }).map((b) => b.textContent)).toEqual(["Use XeLaTeX", "Use LuaLaTeX"]);
  await user.click(screen.getByRole("button", { name: "Use XeLaTeX" }));
  await waitFor(() => expect(bodies(api, "POST /projects/p1/builds")).toEqual([{ profile_id: "pr1" }]));
  expect(bodies(api, "PATCH /profiles/pr1")).toEqual([{ engine: "xelatex" }]);
  const notice = (await screen.findByText("The Final profile now uses XeLaTeX.")).closest("li") as HTMLElement;
  await user.click(within(notice).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(bodies(api, "PATCH /profiles/pr1")).toEqual([{ engine: "xelatex" }, { engine: "auto" }]));
  expect(bodies(api, "POST /projects/p1/builds")).toHaveLength(1);
  expect(screen.queryByText("The Final profile now uses XeLaTeX.")).not.toBeInTheDocument();
});

test("problems: an agent's build of another profile: the buttons act on that profile, and Undo restores its fixed engine", async () => {
  const user = userEvent.setup();
  const { api } = await open({
    project: twoProfiles(),
    routes: {
      "PATCH /profiles/pr2": profile({ id: "pr2", name: "Draft", engine: "lualatex" }),
      "POST /projects/p1/builds": { build_id: "b2" },
      "GET /projects/p1": twoProfiles(),
    },
  });
  render(<Notices />);
  useNotices.setState({ items: [] });
  failed([fontspec]);
  set({ pair: { rootId: "r1", profileId: "pr2" } });
  await user.click(screen.getByRole("button", { name: "Use LuaLaTeX" }));
  await waitFor(() => expect(bodies(api, "POST /projects/p1/builds")).toEqual([{ profile_id: "pr2" }]));
  expect(bodies(api, "PATCH /profiles/pr2")).toEqual([{ engine: "lualatex" }]);
  expect(api.keys()).not.toContain("PATCH /profiles/pr1");
  const notice = (await screen.findByText("The Draft profile now uses LuaLaTeX.")).closest("li") as HTMLElement;
  await user.click(within(notice).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(bodies(api, "PATCH /profiles/pr2")).toEqual([{ engine: "lualatex" }, { engine: "pdflatex" }]));
  expect(bodies(api, "POST /projects/p1/builds")).toHaveLength(1);
});

test("problems: Allow shell commands for this project opens the trust dialog", async () => {
  const user = userEvent.setup();
  await open();
  failed([
    prob({
      category: "shell_escape_blocked",
      message: "Package minted Error: You must invoke LaTeX with the -shell-escape flag.",
      actions: [{ kind: "allow_shell" }],
    }),
  ]);
  expect(within(list()).queryByRole("button", { name: "Review and trust…" })).not.toBeInTheDocument();
  await user.click(within(list()).getByRole("button", { name: "Allow shell commands for this project" }));
  expect(screen.getByRole("dialog", { name: "Trust this project?" })).toBeInTheDocument();
});

test("problems: with several profiles, the empty state names the selected one", async () => {
  await open({ project: twoProfiles() });
  expect(screen.getByText("No builds yet. Press Ctrl+Enter to compile main.tex (Final).")).toBeInTheDocument();
});
