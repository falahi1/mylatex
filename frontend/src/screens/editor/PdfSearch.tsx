import { ChevronDown, ChevronUp, X } from "lucide-react";
import { useEffect, useRef, useState, type RefObject } from "react";
import { Button } from "../../components/Button";
import { findMatches, type Match } from "../../pdf/search";
import type { Viewer } from "../../pdf/viewer";
import styles from "./PdfSearch.module.css";

/** Typing runs the search after this pause (ms), or at once on Enter. */
const PAUSE_MS = 250;

interface PdfSearchProps {
  viewer: Viewer;
  /** Goes up each time a new PDF is shown: the search then runs again on it. */
  loads: number;
  onClose: () => void;
  inputRef?: RefObject<HTMLInputElement | null>;
}

/** The PDF toolbar's search field: a query, the match count, previous and next. Unmounting clears the highlights. */
export function PdfSearch({ viewer, loads, onClose, inputRef }: PdfSearchProps) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ query: string; matches: Match[]; current: number } | null>(null);
  const [noText, setNoText] = useState(false);
  const latest = useRef({ query, viewer });
  latest.current = { query, viewer };
  const runs = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const ownInput = useRef<HTMLInputElement>(null);
  const input = inputRef ?? ownInput;

  /** Searches the PDF shown; the current match is the first at or after the page in view. */
  async function run(q: string) {
    clearTimeout(timer.current);
    const mine = ++runs.current;
    const v = latest.current.viewer;
    let texts: string[][];
    try {
      texts = await v.pageTexts();
    } catch {
      return; // the PDF went away while it was read; the next one runs the search again
    }
    if (mine !== runs.current) return;
    const empty = texts.every((page) => page.every((s) => s.trim() === ""));
    setNoText(empty);
    if (empty || q.trim() === "") {
      setFound(null);
      v.clearMatches();
      return;
    }
    const matches = findMatches(texts, q);
    const after = matches.findIndex((m) => m.page >= v.page);
    const current = matches.length ? Math.max(after, 0) : -1;
    setFound({ query: q, matches, current });
    v.setMatches(matches, current);
  }

  function go(step: 1 | -1) {
    if (!found?.matches.length) return;
    const n = found.matches.length;
    const current = (found.current + step + n) % n;
    setFound({ ...found, current });
    viewer.setMatches(found.matches, current);
  }

  // On opening the PDF's text is read; after a rebuild the search runs again on the new PDF. The old PDF's
  // matches go at once, so Next and Enter do nothing until the new ones arrive.
  useEffect(() => {
    setFound(null);
    void run(latest.current.query);
  }, [loads]);

  useEffect(() => {
    input.current?.focus();
    return () => {
      clearTimeout(timer.current);
      runs.current++;
      latest.current.viewer.clearMatches();
    };
    // The field is focused once, when it opens.
  }, []);

  const n = found?.matches.length ?? 0;
  const count = noText ? "This PDF has no searchable text" : !found ? "" : n === 0 ? "No matches" : `${found.current + 1} of ${n}`;

  return (
    <div role="search" className={styles.search}>
      <input
        ref={input}
        type="text"
        name="pdf-search"
        autoComplete="off"
        spellCheck={false}
        aria-label="Search the PDF"
        placeholder="Search the PDF"
        className={styles.input}
        value={query}
        onChange={(e) => {
          const q = e.target.value;
          setQuery(q);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => void run(q), PAUSE_MS);
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Enter") {
            e.preventDefault();
            if (found?.query === query) go(e.shiftKey ? -1 : 1);
            else void run(query);
          } else if (e.key === "Escape") {
            e.preventDefault();
            onClose();
          }
        }}
      />
      <span role="status" className={noText ? `${styles.count} ${styles.countLong}` : styles.count}>
        {count}
      </span>
      <Button variant="ghost" className={styles.icon} aria-label="Previous match" title="Previous match (Shift+Enter)" disabled={n === 0} onClick={() => go(-1)}>
        <ChevronUp size={16} aria-hidden="true" />
      </Button>
      <Button variant="ghost" className={styles.icon} aria-label="Next match" title="Next match (Enter)" disabled={n === 0} onClick={() => go(1)}>
        <ChevronDown size={16} aria-hidden="true" />
      </Button>
      <Button variant="ghost" className={styles.icon} aria-label="Close search" title="Close search (Esc)" onClick={onClose}>
        <X size={16} aria-hidden="true" />
      </Button>
    </div>
  );
}
