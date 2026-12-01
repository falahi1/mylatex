import { blockOf, lineHits, lineSpan } from "./anchor";
import type { AgentChange } from "./store";

/*
 * A change made by a program outside Studio (spec 6.6): there is no backend record of it, so its blocks live in this
 * window only, as AgentChange entries with a local id. Each changed run of lines (a line diff of the old buffer
 * against the reloaded text) becomes one block, cut and anchored by the same rules as an agent's (anchor.ts).
 */

export const OUTSIDE_LABEL = "Changed by another program";
export const isOutside = (id: string) => id.startsWith("outside:");

/** Above this many lines×lines in the changed middle the diff isn't worked out: the middle is one block. */
const DIFF_CELLS_MAX = 4_000_000;

interface Hunk {
  /** Line indices: old[oldFrom, oldTo) became neu[newFrom, newTo). */
  oldFrom: number;
  oldTo: number;
  newFrom: number;
  newTo: number;
}

/** The runs of lines that differ between `a` and `b` (common head and tail trimmed, longest common subsequence between). */
export function lineHunks(a: string[], b: string[]): Hunk[] {
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const n = a.length - head - tail;
  const m = b.length - head - tail;
  if (n === 0 && m === 0) return [];
  if (n === 0 || m === 0 || n * m > DIFF_CELLS_MAX) return [{ oldFrom: head, oldTo: head + n, newFrom: head, newTo: head + m }];

  // lcs[i][j]: the common length of a[head+i..] and b[head+j..]
  const lcs = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      lcs[i][j] = a[head + i] === b[head + j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);

  const hunks: Hunk[] = [];
  let i = 0;
  let j = 0;
  let open: Hunk | null = null;
  const close = () => {
    if (open) hunks.push(open);
    open = null;
  };
  while (i < n || j < m) {
    if (i < n && j < m && a[head + i] === b[head + j]) {
      close();
      i++;
      j++;
    } else {
      open ??= { oldFrom: head + i, oldTo: head + i, newFrom: head + j, newTo: head + j };
      if (j < m && (i === n || lcs[i][j + 1] >= lcs[i + 1][j])) open.newTo = head + ++j;
      else open.oldTo = head + ++i;
    }
  }
  close();
  return hunks;
}

const splitLines = (s: string) => (s === "" ? [] : s.split(/(?<=\n)/));

let counter = 0;

/** One block per changed run of lines when `old` became `text` (LF texts), ready for the agent store. */
export function outsideChanges(projectId: string, path: string, old: string, text: string, now = new Date()): AgentChange[] {
  const a = splitLines(old);
  const b = splitLines(text);
  const offsets = (lines: string[]) => lines.reduce<number[]>((acc, l) => (acc.push(acc[acc.length - 1] + l.length), acc), [0]);
  const oldAt = offsets(a);
  const newAt = offsets(b);
  const cut = (h: Hunk) => {
    const at = newAt[h.newFrom];
    const block = blockOf(text, at, old.slice(oldAt[h.oldFrom], oldAt[h.oldTo]), text.slice(at, newAt[h.newTo]));
    return { ...block, end: block.start + block.after.length };
  };
  // Hunks whose blocks touch or overlap (a deletion is marked on a neighbouring line) are one block, common lines between included.
  const merged: Hunk[] = [];
  for (const h of lineHunks(a, b)) {
    const last = merged[merged.length - 1];
    if (last && cut(h).start <= cut(last).end) merged[merged.length - 1] = { oldFrom: last.oldFrom, oldTo: h.oldTo, newFrom: last.newFrom, newTo: h.newTo };
    else merged.push(h);
  }
  return merged.map((h) => {
    const { before, after, start } = cut(h);
    const [startLine, endLine] = lineSpan(text, start, after.length);
    const hits = lineHits(text, after);
    return {
      id: `outside:${++counter}`,
      project_id: projectId,
      path,
      label: OUTSIDE_LABEL,
      colour: "agent-other",
      reason: "",
      created_at: now.toISOString(),
      before_text: before,
      after_text: after,
      start_line: startLine,
      end_line: endLine,
      occurrences: hits.length,
      occurrence: hits.indexOf(start),
    };
  });
}
