import { create } from "zustand";
import type { Problem, ProjectOut } from "./api/types";
import { useBuild } from "./stores/build";
import { useEditor, type Marker } from "./stores/editor";

export type Severity = "error" | "warning" | "info";
export type Filters = Record<Severity, boolean>;

const RANK: Record<string, number> = { error: 0, warning: 1, info: 2 };
const rank = (p: Problem) => RANK[p.severity] ?? 3;

/** Overfull boxes: a long report has hundreds, so they get their own collapsed group. */
export const isTypesetting = (p: Problem) => p.category === "overfull";
/** Maps the file a log names to the project path it is, or null (a package file, an absolute path, a generated file). */
export type Resolve = (file: string) => string | null;
const same: Resolve = (f) => f;

/** A problem with a line in a file of the project can be jumped to; one in a generated or outside file cannot. */
export const isJumpable = (p: Problem, resolve: Resolve = same) =>
  !!p.file && p.line !== null && !isTypesetting(p) && resolve(p.file) !== null;

/** Paths from the log may differ from the tree's in case, "./" or slashes. */
export const pathKey = (path: string) => path.replaceAll("\\", "/").replace(/^\.\//, "").toLowerCase();

export interface ProblemGroup {
  /** null: problems the log does not place in a file. */
  file: string | null;
  typesetting: boolean;
  items: Problem[];
}

/** File groups in order of their first error (groups without one after those), then the Typesetting group. */
export function groupProblems(problems: Problem[]): ProblemGroup[] {
  const files = new Map<string | null, Problem[]>();
  const typesetting: Problem[] = [];
  for (const p of problems) {
    if (isTypesetting(p)) typesetting.push(p);
    else files.set(p.file, [...(files.get(p.file) ?? []), p]);
  }
  const groups = [...files].map(([file, items]) => ({
    file,
    typesetting: false,
    items: items
      .map((p, i) => ({ p, i }))
      .sort((a, b) => (a.p.line ?? -1) - (b.p.line ?? -1) || a.i - b.i)
      .map((x) => x.p),
    firstError: items.findIndex((p) => p.severity === "error"),
  }));
  groups.sort((a, b) => Number(a.firstError < 0) - Number(b.firstError < 0));
  const out: ProblemGroup[] = groups.map(({ file, typesetting, items }) => ({ file, typesetting, items }));
  if (typesetting.length) out.push({ file: null, typesetting: true, items: typesetting });
  return out;
}

/** The path in the project (open tab first, else the tree) that `file` names, in the spelling the API uses. */
export function resolveIn(paths: string[]): Resolve {
  const byKey = new Map<string, string>();
  for (const p of [...paths].reverse()) byKey.set(pathKey(p), p);
  return (file) => byKey.get(pathKey(file)) ?? null;
}

export const visibleProblems = (problems: Problem[], filters: Filters) =>
  problems.filter((p) => filters[p.severity as Severity] ?? false);

/** The problem F8 (1) or Shift+F8 (-1) moves to: errors first, cycling; typesetting and unplaced rows are skipped. */
export function nextProblem(
  problems: Problem[],
  current: Problem | null,
  direction: 1 | -1,
  resolve: Resolve = same,
): Problem | null {
  const order = groupProblems(problems)
    .flatMap((g) => g.items)
    .filter((p) => isJumpable(p, resolve))
    .map((p, i) => ({ p, i }))
    .sort((a, b) => rank(a.p) - rank(b.p) || a.i - b.i)
    .map((x) => x.p);
  if (!order.length) return null;
  const at = current ? order.indexOf(current) : -1;
  if (at < 0) return direction === 1 ? order[0] : order[order.length - 1];
  return order[(at + direction + order.length) % order.length];
}

/** The latest build's problems as markers of the open files, keyed by the tab's path. */
export function markersFor(problems: Problem[], openPaths: string[]): Record<string, Marker[]> {
  const byKey = new Map(openPaths.map((p) => [pathKey(p), p]));
  const out: Record<string, Marker[]> = {};
  for (const p of problems) {
    const path = p.file && p.line !== null && !isTypesetting(p) ? byKey.get(pathKey(p.file)) : undefined;
    if (!path) continue;
    (out[path] ??= []).push({ line: p.line as number, severity: p.severity as Severity, message: p.message });
  }
  return out;
}

export interface ActionHandlers {
  install: (file: string) => void;
  open: (path: string) => void;
  trust: () => void;
  retry: () => void;
}

export interface RowAction {
  label: string;
  run: () => void;
  /** Several .bib files: the button opens a menu of them instead of running. */
  choices?: { label: string; run: () => void }[];
}

/**
 * The one action a row offers (spec 6.6). The package database being missing is a TeX status, not a problem
 * (it has its banner), and the backend reports a timeout as a build status without a problem, so neither is here.
 */
export function rowAction(
  problem: Problem,
  ctx: { project: ProjectOut; bibFiles: string[] } & ActionHandlers,
): RowAction | null {
  switch (problem.category) {
    case "missing_package": {
      const file = problem.detail?.file;
      return typeof file === "string" && file ? { label: "Install", run: () => ctx.install(file) } : null;
    }
    case "undefined_citation":
    case "missing_bib": {
      const [first, ...rest] = ctx.bibFiles;
      if (first === undefined) return null;
      if (!rest.length) return { label: `Open ${first.slice(first.lastIndexOf("/") + 1)}`, run: () => ctx.open(first) };
      const choices = ctx.bibFiles.map((f) => ({ label: f, run: () => ctx.open(f) }));
      return { label: "Open .bib file", run: choices[0].run, choices };
    }
    case "latexmkrc_not_run":
    case "shell_escape_blocked":
      return { label: "Review and trust…", run: ctx.trust };
    case "locked_output":
      return { label: "Retry", run: ctx.retry };
    default:
      return null;
  }
}

interface ProblemsUi {
  filters: Filters;
  /** The problem F8 last went to. */
  current: Problem | null;
  /** The project's files (set by the editor screen), to place the files a log names. */
  files: string[];
  setFiles: (files: string[]) => void;
  toggle: (severity: Severity) => void;
  setCurrent: (p: Problem | null) => void;
}

/** Filters live in memory only (spec 6.6): info is off until asked for. */
export const useProblemsUi = create<ProblemsUi>((set) => ({
  filters: { error: true, warning: true, info: false },
  current: null,
  files: [],
  setFiles: (files) => set({ files }),
  toggle: (severity) => set((s) => ({ filters: { ...s.filters, [severity]: !s.filters[severity] } })),
  setCurrent: (current) => set({ current }),
}));

/** Open tabs and the project's files, as one resolver. */
export const currentResolve = (): Resolve =>
  resolveIn([...useEditor.getState().tabs.map((t) => t.path), ...useProblemsUi.getState().files]);

/** Opens the problem's file and puts the cursor on its line. */
export function goToProblem(p: Problem) {
  const resolve = currentResolve();
  if (!isJumpable(p, resolve)) return;
  useProblemsUi.getState().setCurrent(p);
  void useEditor.getState().goTo(resolve(p.file as string) as string, p.line as number);
}

/** F8 and Shift+F8, from anywhere. */
export function stepProblem(direction: 1 | -1) {
  const { filters, current } = useProblemsUi.getState();
  const next = nextProblem(visibleProblems(useBuild.getState().problems, filters), current, direction, currentResolve());
  if (next) goToProblem(next);
}

/**
 * Keeps the open files' markers to the latest finished build: cleared while a new build runs, set when its
 * problems arrive, and added for a file opened later. Markers already shown are left to follow their text.
 * Returns the function that stops it.
 */
export function syncMarkers(): () => void {
  const wanted = () => {
    const b = useBuild.getState();
    return b.state === "building" ? {} : markersFor(b.problems, useEditor.getState().tabs.map((t) => t.path));
  };
  const apply = () => useEditor.setState({ markers: wanted() });
  apply();
  const stopBuild = useBuild.subscribe((s, prev) => {
    if (s.state !== prev.state) return apply();
    if (s.problems === prev.problems) return;
    // Files whose problems are the same ones keep their markers: after a move only the moved files' are made again.
    const [now, old] = [new Set(s.problems), new Set(prev.problems)];
    const changed = new Set([...s.problems.filter((p) => !old.has(p)), ...prev.problems.filter((p) => !now.has(p))].map((p) => pathKey(p.file ?? "")));
    const kept = Object.entries(useEditor.getState().markers).filter(([path]) => !changed.has(pathKey(path)));
    const fresh = Object.entries(wanted()).filter(([path]) => changed.has(pathKey(path)));
    useEditor.setState({ markers: Object.fromEntries([...kept, ...fresh]) });
  });
  const stopTabs = useEditor.subscribe((s, prev) => {
    if (s.tabs.length === prev.tabs.length && s.tabs.every((t, i) => t.path === prev.tabs[i].path)) return;
    const fresh = wanted();
    const add = Object.keys(fresh).filter((p) => !(p in s.markers));
    if (add.length) useEditor.setState({ markers: { ...s.markers, ...Object.fromEntries(add.map((p) => [p, fresh[p]])) } });
  });
  return () => {
    stopBuild();
    stopTabs();
  };
}
