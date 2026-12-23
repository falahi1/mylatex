import { expect, test } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { topItems, useTreeSelection } from "./useTreeSelection";

const ROWS = ["a", "a/1", "a/2", "b", "c"];

function setup(rows = ROWS) {
  const view = renderHook(({ visible }) => useTreeSelection(visible), { initialProps: { visible: rows } });
  type Sel = typeof view.result.current;
  return {
    show: (visible: string[]) => view.rerender({ visible }),
    /** Runs each step as its own user action. */
    run: (...steps: ((s: Sel) => void)[]) => steps.forEach((step) => act(() => step(view.result.current))),
    selected: () => [...view.result.current.selected],
    focused: () => view.result.current.focused,
  };
}

test("selection: a click selects one, Ctrl+click adds and removes", () => {
  const t = setup();
  t.run((s) => s.pick("b"));
  expect(t.selected()).toEqual(["b"]);
  t.run((s) => s.pick("a", { ctrl: true }));
  expect(t.selected()).toEqual(["a", "b"]); // in tree order
  t.run((s) => s.pick("b", { ctrl: true }));
  expect(t.selected()).toEqual(["a"]);
  expect(t.focused()).toBe("b");
  t.run((s) => s.pick("c"));
  expect(t.selected()).toEqual(["c"]);
});

test("selection: Shift+click selects the range from the anchor, in both directions", () => {
  const t = setup();
  t.run((s) => s.pick("a/2"), (s) => s.pick("c", { shift: true }));
  expect(t.selected()).toEqual(["a/2", "b", "c"]);
  t.run((s) => s.pick("a", { shift: true }));
  expect(t.selected()).toEqual(["a", "a/1", "a/2"]);
  t.run((s) => s.pick("c", { ctrl: true }), (s) => s.pick("b", { ctrl: true, shift: true }));
  expect(t.selected()).toEqual(["a", "a/1", "a/2", "b", "c"]);
});

test("selection: focus coming to a row (as a mouse press does) moves neither the selection nor the anchor", () => {
  const t = setup();
  t.run((s) => s.pick("a"), (s) => s.focus("a/2"));
  expect(t.selected()).toEqual(["a"]);
  expect(t.focused()).toBe("a/2");
  t.run((s) => s.pick("a/2", { shift: true }));
  expect(t.selected()).toEqual(["a", "a/1", "a/2"]);
});

test("selection: Shift+arrows grow and shrink it, past the anchor too, and stop at the ends", () => {
  const t = setup();
  t.run((s) => s.one("a/2"), (s) => s.extend(1));
  expect(t.selected()).toEqual(["a/2", "b"]);
  t.run((s) => s.extend(-1));
  expect(t.selected()).toEqual(["a/2"]);
  t.run((s) => s.extend(-1), (s) => s.extend(-1), (s) => s.extend(-1));
  expect(t.selected()).toEqual(["a", "a/1", "a/2"]);
  expect(t.focused()).toBe("a");
});

test("selection: Ctrl+arrows move the focus only, and Ctrl+Space toggles there", () => {
  const t = setup();
  t.run((s) => s.one("a"), (s) => s.moveFocus(1), (s) => s.moveFocus(1));
  expect(t.selected()).toEqual(["a"]);
  expect(t.focused()).toBe("a/2");
  t.run((s) => s.toggleFocused());
  expect(t.selected()).toEqual(["a", "a/2"]);
  t.run((s) => s.toggleFocused());
  expect(t.selected()).toEqual(["a"]);
});

test("selection: Ctrl+A selects every visible item, and one() returns to one", () => {
  const t = setup();
  t.run((s) => s.one("b"), (s) => s.all());
  expect(t.selected()).toEqual(ROWS);
  expect(t.focused()).toBe("b");
  t.run((s) => s.one("b"));
  expect(t.selected()).toEqual(["b"]);
});

test("selection: a path that leaves the tree leaves the selection, and doesn't come back with it", () => {
  const t = setup();
  t.run((s) => s.pick("a"), (s) => s.pick("a/2", { ctrl: true }));
  t.show([...ROWS]);
  expect(t.selected()).toEqual(["a", "a/2"]);
  t.show(["a", "b", "c"]);
  expect(t.selected()).toEqual(["a"]);
  expect(t.focused()).toBeNull();
  t.show(ROWS);
  expect(t.selected()).toEqual(["a"]);
  // The anchor went too, so a range starts at the row that is clicked.
  t.run((s) => s.pick("c", { shift: true }));
  expect(t.selected()).toEqual(["c"]);
});

test("selection: it follows a renamed item and what is inside it, whether the tree or the news comes first", () => {
  const after = ["b", "c", "z", "z/1", "z/2"];
  const newsFirst = setup();
  newsFirst.run((s) => s.pick("b"), (s) => s.pick("a/2", { ctrl: true }), (s) => s.rename("a", "z"));
  expect(newsFirst.selected()).toEqual(["b"]); // never a path that isn't shown
  expect(newsFirst.focused()).toBeNull();
  newsFirst.show(after);
  expect(newsFirst.selected()).toEqual(["b", "z/2"]);
  expect(newsFirst.focused()).toBe("z/2");

  const treeFirst = setup();
  treeFirst.run((s) => s.pick("b"), (s) => s.pick("a/2", { ctrl: true }));
  treeFirst.show(after);
  treeFirst.run((s) => s.rename("a", "z"));
  expect(treeFirst.selected()).toEqual(["b", "z/2"]);
  expect(treeFirst.focused()).toBe("z/2");
});

test("selection: news of a move doesn't bring back a selection the user has since replaced", () => {
  const t = setup();
  t.run((s) => s.pick("a/2"));
  t.show(["b", "c", "z", "z/1", "z/2"]);
  t.run((s) => s.pick("b"), (s) => s.rename("a", "z"));
  expect(t.selected()).toEqual(["b"]);
});

test("topItems drops what is inside another selected folder", () => {
  expect(topItems(["a/1", "a", "ab", "b/x/y", "b/x/z", "b"])).toEqual(["a", "ab", "b"]);
  expect(topItems(new Set(["a/1", "a/2"]))).toEqual(["a/1", "a/2"]);
});

test("selection: an item hidden when the user next changes the selection doesn't come back", () => {
  const closed = ["a", "b", "c"];
  const opened = ["a", "a/z", "b", "c"];
  // The tree first: "z" went into the closed folder "a".
  const treeFirst = setup(["a", "b", "c", "z"]);
  treeFirst.run((s) => s.pick("b"), (s) => s.pick("z", { ctrl: true }));
  treeFirst.show(closed);
  treeFirst.run((s) => s.rename("z", "a/z"), (s) => s.pick("c", { ctrl: true }));
  treeFirst.show(opened);
  expect(treeFirst.selected()).toEqual(["b", "c"]);

  // The news first, and the user changes the selection before the tree is read again.
  const change: ((s: ReturnType<typeof useTreeSelection>) => void)[] = [
    (s) => s.pick("c", { ctrl: true }),
    (s) => s.pick("c", { ctrl: true, shift: true }),
    (s) => s.toggleFocused(),
  ];
  for (const step of change) {
    const newsFirst = setup(["a", "b", "c", "z"]);
    newsFirst.run((s) => s.pick("b"), (s) => s.pick("z", { ctrl: true }), (s) => s.rename("z", "a/z"), (s) => s.focus("c"), step);
    newsFirst.show(opened);
    expect(newsFirst.selected()).not.toContain("a/z");
  }
});
