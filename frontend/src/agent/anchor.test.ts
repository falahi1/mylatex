import { expect, test } from "vitest";
import raw from "./anchor.cases.json?raw";
import { blockOf, lineHits, lineSpan, locate, trimBlock } from "./anchor";

interface Cases {
  lineHits: { text: string; part: string; hits: number[] }[];
  edits: {
    text: string; old: string; new: string; result: string; at: number; before: string; after: string;
    start: number; startLine: number; endLine: number; occurrences: number; occurrence: number;
  }[];
  trims: { result: string; before: string; after: string; start: number; trimmed: [string, string, number] }[];
  locate: { text: string; after: string; occurrences: number; occurrence: number; at: number | null }[];
}
const cases = JSON.parse(raw) as Cases;

// The same cases run against the backend's rules (tests/backend/test_agent_window_edits.py).
test("anchor: whole-line copies, as the backend counts them", () => {
  for (const c of cases.lineHits) expect(lineHits(c.text, c.part), JSON.stringify(c)).toEqual(c.hits);
});

test("anchor: an edit's block is the whole lines it touches", () => {
  for (const c of cases.edits) {
    const at = c.text.indexOf(c.old);
    const result = c.text.slice(0, at) + c.new + c.text.slice(at + c.old.length);
    expect([result, at]).toEqual([c.result, c.at]);
    const block = blockOf(result, at, c.old, c.new);
    expect(block, JSON.stringify(c)).toEqual({ before: c.before, after: c.after, start: c.start });
    expect(lineSpan(result, block.start, block.after.length)).toEqual([c.startLine, c.endLine]);
    const hits = lineHits(result, block.after);
    expect([hits.length, hits.indexOf(block.start)]).toEqual([c.occurrences, c.occurrence]);
  }
});

test("anchor: the unchanged lines around an edit are left out of its block, unless the rest is not unique", () => {
  for (const c of cases.trims) {
    const { before, after, start } = trimBlock(c.result, { before: c.before, after: c.after, start: c.start });
    expect([before, after, start], JSON.stringify(c)).toEqual(c.trimmed);
  }
});

test("anchor: a block is found again as the same copy among as many copies", () => {
  for (const c of cases.locate) {
    expect(locate(c.text, { after_text: c.after, occurrences: c.occurrences, occurrence: c.occurrence }), JSON.stringify(c)).toBe(c.at);
  }
});
