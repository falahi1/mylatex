import { useState } from "react";
import { movedPath } from "../../stores/editorShared";

interface Selection {
  selected: ReadonlySet<string>;
  /** The row the keyboard is on; it need not be selected. */
  focused: string | null;
  /** Where a Shift range starts. */
  anchor: string | null;
  /** The selection before rows last came or went, until the user changes it: a moved file may leave the tree before the news of its move. */
  before?: Selection;
}

const only = (path: string): Selection => ({ selected: new Set([path]), focused: path, anchor: path });

/** The paths that are not inside another of them: a selected folder stands for everything in it. */
export function topItems(paths: Iterable<string>): string[] {
  const all = new Set(paths);
  const covered = (path: string) => {
    for (let i = path.lastIndexOf("/"); i > 0; i = path.lastIndexOf("/", i - 1)) if (all.has(path.slice(0, i))) return true;
    return false;
  };
  return [...all].filter((p) => !covered(p));
}

function without(s: Selection, visible: string[]): Selection {
  const shown = new Set(visible);
  const kept = (p: string | null) => (p !== null && shown.has(p) ? p : null);
  return {
    selected: new Set([...s.selected].filter((p) => shown.has(p))),
    focused: kept(s.focused),
    anchor: kept(s.anchor),
    before: { ...s, before: undefined },
  };
}

/** Which of the tree's `visible` rows (paths, top to bottom) are selected. A row that goes away leaves the selection. */
export function useTreeSelection(visible: string[]) {
  const [state, setState] = useState<Selection>({ selected: new Set(), focused: null, anchor: null });
  const [seen, setSeen] = useState(visible);
  if (visible.length !== seen.length || visible.some((p, i) => p !== seen[i])) {
    setSeen(visible);
    setState((s) => without(s, visible));
  }

  function range(from: string, to: string): string[] {
    const [a, b] = [visible.indexOf(from), visible.indexOf(to)];
    return a < 0 || b < 0 ? [to] : visible.slice(Math.min(a, b), Math.max(a, b) + 1);
  }

  /** The row `delta` away from `path`, or the last one there is. */
  function next(path: string | null, delta: 1 | -1): string | null {
    const i = path === null ? -1 : visible.indexOf(path);
    return i < 0 ? null : visible[Math.max(0, Math.min(visible.length - 1, i + delta))];
  }

  /** What the user sees selected. A change they make starts from this, so an item hidden by then can't come back. */
  const shown = (s: Selection) => visible.filter((p) => s.selected.has(p));

  function toggled(s: Selection, path: string): Selection {
    const selected = new Set(shown(s));
    if (!selected.delete(path)) selected.add(path);
    return { selected, focused: path, anchor: path };
  }

  return {
    // Neither is ever a path that isn't shown; the selection is in tree order.
    selected: new Set(shown(state)) as ReadonlySet<string>,
    focused: state.focused !== null && visible.includes(state.focused) ? state.focused : null,
    /** A click on a row. */
    pick: (path: string, { ctrl, shift }: { ctrl?: boolean; shift?: boolean } = {}) =>
      setState((s) => {
        if (!shift) return ctrl ? toggled(s, path) : only(path);
        const anchor = s.anchor ?? path;
        return { selected: new Set([...(ctrl ? shown(s) : []), ...range(anchor, path)]), focused: path, anchor };
      }),
    /** The focus came to a row. The selection stays: a mouse press focuses a row before its click is known. */
    focus: (path: string) => setState((s) => (s.focused === path ? s : { ...s, focused: path })),
    extend: (delta: 1 | -1) =>
      setState((s) => {
        const focused = next(s.focused, delta);
        if (focused === null) return s;
        const anchor = s.anchor ?? s.focused!;
        return { selected: new Set(range(anchor, focused)), focused, anchor };
      }),
    moveFocus: (delta: 1 | -1) => setState((s) => ({ ...s, focused: next(s.focused, delta) ?? s.focused })),
    toggleFocused: () => setState((s) => (s.focused === null ? s : toggled(s, s.focused))),
    all: () => setState((s) => ({ selected: new Set(visible), focused: s.focused, anchor: s.anchor })),
    one: (path: string) => setState(only(path)),
    /** An item is at another path now; what is inside a folder goes with it. */
    rename: (from: string, to: string) =>
      setState((s) => {
        const follow = (p: string) => movedPath(p, from, to) ?? p;
        // One the tree lost before this news comes back only if its new place is on show.
        const back = (p: string | null | undefined) => {
          const now = p && movedPath(p, from, to);
          return now && visible.includes(now) ? now : null;
        };
        return {
          selected: new Set([...[...s.selected].map(follow), ...[...(s.before?.selected ?? [])].flatMap((p) => back(p) ?? [])]),
          focused: s.focused !== null ? follow(s.focused) : back(s.before?.focused),
          anchor: s.anchor !== null ? follow(s.anchor) : back(s.before?.anchor),
          before: s.before,
        };
      }),
  };
}
