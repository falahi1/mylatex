import { render } from "@testing-library/react";
import { vi } from "vitest";
import { EditorScreen, type EditorCommands } from "../screens/editor/EditorScreen";
import { useProjects } from "../stores/projects";
import { useSession } from "../stores/session";
import { useEditor, type Tab } from "../stores/editor";
import { newTabId } from "../stores/editorShared";
import { useSettings } from "../stores/settings";
import { project, treeFixture } from "./fixtures";
import { mockApi } from "./mockApi";
import type { ProjectOut } from "../api/types";

export function commands() {
  return {
    onCompile: vi.fn<() => void>(),
    onStop: vi.fn<() => void>(),
    onSave: vi.fn<() => void>(),
    onSaveAll: vi.fn<() => void>(),
    onNextProblem: vi.fn<() => void>(),
    onPreviousProblem: vi.fn<() => void>(),
    onOpenFile: vi.fn<(path: string) => void>(),
  } satisfies EditorCommands;
}

/** The routes an open editor asks for; pass more (or overrides) in `extra`. */
export function editorRoutes(extra: Record<string, unknown> = {}) {
  return {
    "GET /session": { session: null },
    "PUT /session": undefined,
    "GET /projects/p1/tree": treeFixture,
    "GET /projects/p1/drafts": [],
    "GET /projects/p1/analysis/roots": [
      { rel_path: "main.tex", score: 9, reasons: [] },
      { rel_path: "chapters/intro.tex", score: 1, reasons: [] },
    ],
    "GET /projects/p1/settings": { "compile.default_engine": { value: "pdflatex", source: "default" } },
    ...extra,
  };
}

export function renderEditor(
  opts: {
    project?: ProjectOut;
    routes?: Record<string, unknown>;
    /** Paths open in tabs with unsaved edits. */
    unsaved?: string[];
    commands?: Partial<EditorCommands>;
  } = {},
) {
  const p = opts.project ?? project();
  const api = mockApi(editorRoutes(opts.routes));
  useProjects.setState({
    projects: [p, project({ id: "p2", name: "notes", path: "C:\\Users\\a\\LaTeX\\notes", last_opened_at: "2026-01-03T00:00:00Z" })],
    current: p.id,
    loaded: true,
    tex: null,
  });
  useSession.setState({ windows: [], loaded: false });
  useSettings.setState({ values: {} });
  useEditor.getState().leave();
  useEditor.getState().enter(p.id);
  const tabs: Tab[] = (opts.unsaved ?? []).map((path) => ({
    id: newTabId(),
    path,
    text: "",
    baseHash: "h",
    encoding: "utf-8",
    eol: "lf",
    unsaved: true,
    diskChanged: false,
    state: "normal",
    cursor: { line: 1, column: 1 },
    scrollTop: 0,
  }));
  useEditor.setState({ tabs, active: null });
  const cmd = { ...commands(), ...opts.commands };
  const view = render(<EditorScreen projectId={p.id} commands={cmd} />);
  return { api, cmd, ...view };
}
