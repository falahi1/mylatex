/**
 * How an agent's block is cut and found again: the backend's rules (backend/studio/agent/changes.py `_block`,
 * `_line_span`, `_line_hits`, `_locate`), mirrored here; anchor.cases.json is checked against both.
 * Offsets are into the LF text of a tab; only texts, line numbers and counts go to the backend.
 */

/** The block an edit of `old` into `neu` at `at` made in `result`: the whole lines it touches, before and after. */
export function blockOf(result: string, at: number, old: string, neu: string): { before: string; after: string; start: number } {
  let start = lastNewlineBefore(result, at) + 1;
  let end = at + neu.length;
  if (!neu.endsWith("\n")) {
    const nl = result.indexOf("\n", end);
    end = nl < 0 ? result.length : nl + 1;
  }
  if (start === end && at) start = lastNewlineBefore(result, at - 1) + 1; // a deletion at the very end: the line before
  return { before: result.slice(start, at) + old + result.slice(at + neu.length, end), after: result.slice(start, end), start };
}

/** The last newline before offset `end`, or -1 (Python's rfind("\n", 0, end)). */
const lastNewlineBefore = (s: string, end: number) => (end > 0 ? s.lastIndexOf("\n", end - 1) : -1);

/** First and last line (1-based) of text[at, at + length); an empty block is on one line. */
export function lineSpan(text: string, at: number, length: number): [number, number] {
  const first = count(text.slice(0, at)) + 1;
  return [first, first + count(text.slice(at, at + length).slice(0, -1))];
}

const count = (s: string) => s.split("\n").length - 1;

/** Where `part` occurs as whole lines: starting at a line start and ending at a line end. */
export function lineHits(text: string, part: string): number[] {
  if (!part) return text ? [] : [0];
  const hits: number[] = [];
  for (let i = text.indexOf(part); i >= 0; i = text.indexOf(part, i + 1)) {
    const end = i + part.length;
    if ((i === 0 || text[i - 1] === "\n") && (part.endsWith("\n") || end === text.length || text[end] === "\n")) hits.push(i);
  }
  return hits;
}

/** Where the block is now: the same copy of after_text among as many copies as when it was applied; null when unsure. */
export function locate(text: string, c: { after_text: string; occurrences: number; occurrence: number }): number | null {
  const hits = lineHits(text, c.after_text);
  return hits.length === c.occurrences ? (hits[c.occurrence] ?? null) : null;
}
