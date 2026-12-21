import type { MainFileOut, ProfileOut, ProjectOut, SettingValue, TexStatus, TreeNode, TreeOut } from "../api/types";

export function project(over: Partial<ProjectOut> = {}): ProjectOut {
  return {
    id: "p1",
    path: "C:\\Users\\a\\LaTeX\\thesis",
    name: "thesis",
    output_slug: "thesis-1",
    trust: "trusted",
    default_root: "main.tex",
    pinned: false,
    created_at: "2026-01-01T00:00:00Z",
    last_opened_at: "2026-01-02T00:00:00Z",
    missing: false,
    roots: ["main.tex"],
    main_files: [mainFile()],
    selected: { root_id: "r1", profile_id: "pr1" },
    ...over,
  };
}

export function profile(over: Partial<ProfileOut> = {}): ProfileOut {
  return {
    id: "pr1",
    name: "Default",
    engine: "auto",
    bib_mode: "auto",
    extra_args: [],
    job_name: null,
    timeout_s: null,
    memory_mb: null,
    resolved_engine: "pdflatex",
    ...over,
  };
}

export function mainFile(over: Partial<MainFileOut> = {}): MainFileOut {
  return { id: "r1", rel_path: "main.tex", detected: "auto", missing: false, profile_id: "pr1", profiles: [profile()], ...over };
}

const tool = (version: string | null) => ({ path: "C:\TeX\bin\tool.exe", version });

export const readyTex: TexStatus = {
  tools: {
    latexmk: tool("Latexmk, John Collins, 4.86a. Version 4.86a"),
    pdflatex: tool("pdfTeX 3.141592653-2.6-1.40.26"),
    kpsewhich: tool(null),
    perl: tool("This is perl 5, version 38, subversion 2 (v5.38.2) built for MSWin32-x64-multi-thread"),
    biber: tool("biber version: 2.20"),
    miktex: tool(null),
  },
  package_db_ok: true,
  ready: true,
  auto_install: "never",
};

const node = (path: string, over: Partial<TreeNode> = {}): TreeNode => ({
  name: path.split("/").pop() ?? path,
  path,
  kind: "file",
  file_class: "source",
  size: 10,
  children: null,
  unreadable: false,
  ...over,
});

/** A small project tree: a folder, the main file, a bib file, an image and a leftover. */
export const treeFixture: TreeOut = {
  root: node("", {
    name: "thesis",
    kind: "dir",
    file_class: null,
    size: null,
    children: [
      node("chapters", { kind: "dir", file_class: null, size: null, children: [node("chapters/intro.tex")] }),
      node("main.tex"),
      node("main.aux", { file_class: "generated" }),
      node("fig.png", { file_class: "asset" }),
      node("refs.bib"),
    ],
  }),
  truncated: false,
  conflict_copies: [],
};

/** Every setting at its default (backend/studio/projects/settings.py), with whether a project may override it. */
const SETTING_DEFAULTS: Record<string, [unknown, boolean]> = {
  "general.default_project_dir": ["C:\\Users\\a\\Documents\\LaTeX", false],
  "general.output_root": ["C:\\Users\\a\\AppData\\Local\\LocalLaTeXStudio\\builds", false],
  "ui.font": ["IBM Plex Sans", false],
  "ui.scale": [100, false],
  "editor.font": ["IBM Plex Mono", false],
  "editor.font_size": [13, true],
  "editor.theme": ["system", false],
  "editor.tab_width": [2, true],
  "editor.wrap": [true, true],
  "editor.autosave": [false, true],
  "compile.default_engine": ["pdflatex", true],
  "compile.timeout_s": [120, true],
  "compile.memory_mb": [4096, true],
  "compile.auto_compile": [false, true],
  "preview.default_zoom": ["fit-width", true],
  "tex.bin_dir": [null, false],
  "pdf.save_mode": ["ask", true],
  "pdf.save_folder": [null, true],
  "build.keep_days": [30, false],
  "build.max_mb": [2048, false],
};

/** GET /settings (or /projects/{id}/settings): every key, with `over` as {value, source} changes. */
export function settingsBody(over: Record<string, { value: unknown; source: SettingValue["source"] }> = {}): Record<string, SettingValue> {
  return Object.fromEntries(
    Object.entries(SETTING_DEFAULTS).map(([key, [value, project_override]]) => [
      key,
      { project_override, ...(over[key] ?? { value, source: "default" }) },
    ]),
  );
}
