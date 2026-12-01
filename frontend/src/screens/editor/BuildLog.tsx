import { useEffect, useRef } from "react";
import { useBuild } from "../../stores/build";
import { SHORTCUTS } from "./keys";
import styles from "./BuildLog.module.css";

interface BuildLogProps {
  /** The main file's name for the empty-state sentence. */
  rootName: string;
}

/** The latexmk output: streamed while building, then the stored log of the build. */
export function BuildLog({ rootName }: BuildLogProps) {
  const log = useBuild((s) => s.log);
  const state = useBuild((s) => s.state);
  const box = useRef<HTMLPreElement>(null);
  const pinned = useRef(true);

  // Follows the output unless the reader has scrolled up.
  useEffect(() => {
    const el = box.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [log]);

  if (state === "never" && !log) {
    return (
      <p className={styles.empty}>
        No builds yet. Press {SHORTCUTS.compile} to compile {rootName}.
      </p>
    );
  }
  return (
    <pre
      ref={box}
      className={styles.log}
      tabIndex={0}
      aria-label="Build log"
      aria-busy={state === "building"}
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
      }}
    >
      {log || (state === "building" ? "Waiting for output…" : "No log for this build.")}
    </pre>
  );
}
