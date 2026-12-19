import { expect, it } from "vitest";
import { findMatches } from "./search";

// pages[p][i] is the text of item i on page p + 1, as the viewer's pageTexts gives it: an item followed by a
// line break (pdf.js's hasEOL) ends in "\n".

it("ignores case and treats runs of whitespace and line breaks as one space", () => {
  const pages = [["The Quick  brown\n", "\n", "fox\t jumps"]];
  expect(findMatches(pages, "quick brown fox")).toEqual([
    { page: 1, start: { item: 0, offset: 4 }, end: { item: 2, offset: 3 } },
  ]);
  expect(findMatches(pages, "QUICK   Brown\nFOX")).toHaveLength(1);
  expect(findMatches(pages, "brown fox jumps")).toEqual([
    { page: 1, start: { item: 0, offset: 11 }, end: { item: 2, offset: 10 } },
  ]);
});

it("matches 'fi' against the ligature 'ﬁ' (NFKC)", () => {
  // "ﬁ" is one character in the item but two after NFKC: offsets after it are still the item's own.
  const pages = [["The ﬁrst ﬁx: it ﬂows"]];
  expect(findMatches(pages, "first")).toEqual([{ page: 1, start: { item: 0, offset: 4 }, end: { item: 0, offset: 8 } }]);
  expect(findMatches(pages, "it")).toEqual([{ page: 1, start: { item: 0, offset: 13 }, end: { item: 0, offset: 15 } }]);
  expect(findMatches(pages, "fi")).toHaveLength(2);
  expect(findMatches(pages, "FLOWS")).toEqual([{ page: 1, start: { item: 0, offset: 16 }, end: { item: 0, offset: 20 } }]);
  // The query is normalised too.
  expect(findMatches([["first"]], "ﬁrst")).toHaveLength(1);
});

it("matches across two items on one page, never across pages", () => {
  const pages = [["Hello wor", "ld, the end"], ["of it"]];
  expect(findMatches(pages, "world")).toEqual([{ page: 1, start: { item: 0, offset: 6 }, end: { item: 1, offset: 2 } }]);
  expect(findMatches(pages, "end of")).toEqual([]);
  expect(findMatches(pages, "of it")).toEqual([{ page: 2, start: { item: 0, offset: 0 }, end: { item: 0, offset: 5 } }]);
});

it("finds every match in page order, without overlaps, and nothing for an empty query", () => {
  const pages = [["aaa a"], [], ["", "A"]];
  expect(findMatches(pages, "aa").map((m) => [m.page, m.start.offset])).toEqual([[1, 0]]);
  expect(findMatches(pages, "a").map((m) => m.page)).toEqual([1, 1, 1, 1, 3]);
  expect(findMatches(pages, "a")[4].start).toEqual({ item: 1, offset: 0 });
  expect(findMatches(pages, "")).toEqual([]);
  expect(findMatches(pages, "  \n")).toEqual([]);
});
