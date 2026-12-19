import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { Match } from "../../pdf/search";
import type { Viewer } from "../../pdf/viewer";
import { PdfSearch } from "./PdfSearch";

/** A viewer with only what the search uses; `texts` is what pageTexts gives. */
function fakeViewer(texts: string[][]) {
  return {
    page: 1,
    pageTexts: vi.fn(async () => texts),
    setMatches: vi.fn<(m: Match[], current: number) => void>(),
    clearMatches: vi.fn(),
  };
}
type Fake = ReturnType<typeof fakeViewer>;

/** Twelve "cat"s: three on each of pages 1 to 4. */
const CATS = Array.from({ length: 4 }, () => ["cat and cat\n", "and a cat"]);

const field = () => screen.getByRole("textbox", { name: "Search the PDF" }) as HTMLInputElement;
const count = () => screen.getByRole("status").textContent;
const settle = () => act(async () => {});
/** The index of the current match in the last setMatches call. */
const current = (v: Fake) => v.setMatches.mock.lastCall?.[1];

function show(v: Fake, loads = 1, onClose = () => {}) {
  const r = render(<PdfSearch viewer={v as unknown as Viewer} loads={loads} onClose={onClose} />);
  return { ...r, rerender: (n: number) => r.rerender(<PdfSearch viewer={v as unknown as Viewer} loads={n} onClose={onClose} />) };
}

async function search(text: string) {
  fireEvent.change(field(), { target: { value: text } });
  fireEvent.keyDown(field(), { key: "Enter" });
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});
afterEach(() => {
  vi.useRealTimers();
});

it("opens with the field focused and reads the PDF's text once", async () => {
  const v = fakeViewer(CATS);
  show(v);
  await settle();
  expect(field()).toHaveFocus();
  expect(v.pageTexts).toHaveBeenCalledTimes(1);
});

it("shows '3 of 12' and 'No matches'", async () => {
  const v = fakeViewer(CATS);
  show(v);
  await search("CAT");
  expect(count()).toBe("1 of 12");
  fireEvent.keyDown(field(), { key: "Enter" });
  fireEvent.keyDown(field(), { key: "Enter" });
  expect(count()).toBe("3 of 12");
  expect(v.setMatches.mock.lastCall?.[0]).toHaveLength(12);
  await search("dog");
  expect(count()).toBe("No matches");
});

it("Enter goes to the next match and Shift+Enter to the previous, wrapping round", async () => {
  const v = fakeViewer([["one cat", " two cat"], ["three cat"]]);
  show(v);
  await search("cat");
  expect(count()).toBe("1 of 3");
  fireEvent.keyDown(field(), { key: "Enter", shiftKey: true });
  expect(count()).toBe("3 of 3");
  expect(current(v)).toBe(2);
  fireEvent.keyDown(field(), { key: "Enter" });
  expect(count()).toBe("1 of 3");
  expect(current(v)).toBe(0);
  // The buttons do the same.
  fireEvent.click(screen.getByRole("button", { name: "Next match" }));
  expect(count()).toBe("2 of 3");
  fireEvent.click(screen.getByRole("button", { name: "Previous match" }));
  expect(count()).toBe("1 of 3");
});

it("Esc closes the field and clears the highlights", async () => {
  const v = fakeViewer(CATS);
  const onClose = vi.fn();
  const r = show(v, 1, onClose);
  await search("cat");
  fireEvent.keyDown(field(), { key: "Escape" });
  expect(onClose).toHaveBeenCalledTimes(1);
  r.unmount(); // the pane takes the field away
  expect(v.clearMatches).toHaveBeenCalled();
});

it("runs on Enter or after a short pause, not on every key", async () => {
  const v = fakeViewer(CATS);
  show(v);
  await settle();
  for (const text of ["c", "ca", "cat"]) {
    fireEvent.change(field(), { target: { value: text } });
    act(() => vi.advanceTimersByTime(100));
  }
  await settle();
  expect(v.setMatches).not.toHaveBeenCalled();
  act(() => vi.advanceTimersByTime(250));
  await settle();
  expect(v.setMatches).toHaveBeenCalledTimes(1);
  expect(count()).toBe("1 of 12");
  // Enter runs a changed query at once.
  fireEvent.change(field(), { target: { value: "and a" } });
  fireEvent.keyDown(field(), { key: "Enter" });
  await settle();
  expect(count()).toBe("1 of 4");
  act(() => vi.advanceTimersByTime(1000)); // the pause's run was cancelled
  await settle();
  expect(v.setMatches).toHaveBeenCalledTimes(2);
});

it("a PDF with no text says 'This PDF has no searchable text'", async () => {
  const v = fakeViewer([["", "\n"], []]);
  show(v);
  await settle();
  expect(count()).toBe("This PDF has no searchable text");
  await search("cat");
  expect(count()).toBe("This PDF has no searchable text");
  expect(screen.getByRole("button", { name: "Next match" })).toBeDisabled();
});

it("after a rebuild the field stays open and the current match is the first at or after the page in view", async () => {
  const v = fakeViewer(CATS);
  const r = show(v, 1);
  await search("cat");
  v.page = 3;
  v.pageTexts.mockResolvedValue([["cat"], ["cat"], ["no"], ["cat", " cat"], ["cat"]]);
  const asked = v.pageTexts.mock.calls.length;
  r.rerender(2); // a new PDF was loaded
  await settle();
  expect(v.pageTexts).toHaveBeenCalledTimes(asked + 1); // the new PDF's text
  expect(field().value).toBe("cat");
  expect(count()).toBe("3 of 5"); // page 3 has none: the first on page 4
  expect(current(v)).toBe(2);
  // Past the last match it wraps to the first.
  v.page = 6;
  r.rerender(3);
  await settle();
  expect(count()).toBe("1 of 5");
});

it("after a rebuild, Next and Enter do nothing until the new PDF's matches arrive", async () => {
  const v = fakeViewer(CATS);
  const r = show(v, 1);
  await search("cat");
  expect(count()).toBe("1 of 12");
  const waiting: ((t: string[][]) => void)[] = [];
  v.pageTexts.mockImplementation(() => new Promise((res) => waiting.push(res)));
  const calls = v.setMatches.mock.calls.length;
  r.rerender(2); // a new PDF was loaded; its text is still being read
  await settle();
  fireEvent.keyDown(field(), { key: "Enter" });
  fireEvent.click(screen.getByRole("button", { name: "Next match" }));
  await settle();
  expect(v.setMatches).toHaveBeenCalledTimes(calls); // nothing moved over the old PDF's matches
  expect(count()).toBe("");
  expect(screen.getByRole("button", { name: "Next match" })).toBeDisabled();
  for (const res of waiting) res([["cat"], ["cat"]]);
  await settle();
  expect(count()).toBe("1 of 2");
});

it("an answer for an older PDF is dropped", async () => {
  const v = fakeViewer(CATS);
  let release: (t: string[][]) => void = () => {};
  v.pageTexts.mockImplementationOnce(() => new Promise((r) => (release = r)));
  const r = show(v, 1);
  r.rerender(2);
  fireEvent.change(field(), { target: { value: "cat" } });
  fireEvent.keyDown(field(), { key: "Enter" });
  await settle();
  expect(count()).toBe("1 of 12");
  release([[]]); // the first PDF's (empty) text arrives late
  await settle();
  expect(count()).toBe("1 of 12");
});
