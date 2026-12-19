/** A place in a page's text: item `item` (as pdf.js's getTextContent lists them), character `offset` of its own string. */
export interface TextPoint {
  item: number;
  offset: number;
}

/** One match on page `page` (from 1), from `start` up to `end` (exclusive), in the items' own strings. */
export interface Match {
  page: number;
  start: TextPoint;
  end: TextPoint;
}

/** A page's text as searched: lower case, NFKC, whitespace runs as one space; each character's source in the items. */
interface Prepared {
  text: string;
  item: number[];
  from: number[];
  to: number[];
}

const SPACE = /\s/;
/** A combining mark: kept with the character before it, so NFKC can compose them. */
const MARK = /\p{M}/u;

/** NFKC, then lower case one character at a time (so a final sigma does not depend on what follows it). */
const fold = (piece: string) => piece.normalize("NFKC").toLowerCase().replaceAll("ς", "σ");

function prepare(items: string[]): Prepared {
  const out: Prepared = { text: "", item: [], from: [], to: [] };
  const chars: string[] = [];
  let lastSpace = true; // whitespace at the page's start is dropped
  items.forEach((str, i) => {
    let at = 0;
    while (at < str.length) {
      // One source character (a surrogate pair counts as one) and the marks after it.
      let end = at + (str.codePointAt(at)! > 0xffff ? 2 : 1);
      while (end < str.length && MARK.test(String.fromCodePoint(str.codePointAt(end)!))) end += str.codePointAt(end)! > 0xffff ? 2 : 1;
      const piece = str.slice(at, end);
      for (const c of piece.charCodeAt(0) < 0x80 && end - at === 1 ? piece.toLowerCase() : fold(piece)) {
        const space = SPACE.test(c);
        if (space && lastSpace) continue;
        lastSpace = space;
        chars.push(space ? " " : c);
        for (let k = 0; k < c.length; k++) {
          out.item.push(i);
          out.from.push(at);
          out.to.push(end);
        }
      }
      at = end;
    }
  });
  out.text = chars.join("");
  return out;
}

/** Pages already prepared, by the array pageTexts gave (kept for that PDF, so typing does not prepare them again). */
const prepared = new WeakMap<string[][], Prepared[]>();

/**
 * Every match of `query` in `pages` (pages[p][i] is item i of page p + 1), in page order, without overlaps.
 * Case is ignored, both sides are NFKC-normalised (so "fi" finds the ligature "ﬁ") and runs of whitespace and line
 * breaks count as one space. A match may run across items on a page, never across pages. The query's leading and
 * trailing whitespace is ignored, so a match starts and ends on a character of an item.
 */
export function findMatches(pages: string[][], query: string): Match[] {
  const q = prepare([query]).text.trimEnd();
  if (!q) return [];
  let all = prepared.get(pages);
  if (!all) {
    all = pages.map(prepare);
    prepared.set(pages, all);
  }
  const matches: Match[] = [];
  all.forEach((p, index) => {
    for (let at = p.text.indexOf(q); at !== -1; at = p.text.indexOf(q, at + q.length)) {
      const last = at + q.length - 1;
      matches.push({
        page: index + 1,
        start: { item: p.item[at], offset: p.from[at] },
        end: { item: p.item[last], offset: p.to[last] },
      });
    }
  });
  return matches;
}
