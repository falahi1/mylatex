import { CircleAlert, CircleCheck, LoaderCircle, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { stopBuild, useBuild, useRunning } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { useProjects } from "../../stores/projects";
import { ENGINES, type EngineId } from "./useEngine";
import styles from "./StatusBar.module.css";

interface StatusBarProps {
  engine: EngineId;
  cursor?: { line: number; column: number };
  encoding?: string;
  eol?: string;
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Whole seconds since `since`, ticking once a second while it is set. */
function useElapsed(since: number | null) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (since === null) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [since]);
  return since === null ? 0 : Math.max(0, Math.floor((now - since) / 1000));
}

/** The build result of spec 6.5. */
function BuildResult() {
  const state = useBuild((s) => s.state);
  const finished = useBuild((s) => s.finished);
  // The project's running build, of whichever main file and profile; the result below is the selected one's.
  const { running, elsewhere } = useRunning();
  const pass = running?.pass ?? null;
  const elapsed = useElapsed(running?.startedAt ?? null);
  if (running) {
    const tool = pass ? (ENGINES.find((e) => e.id === pass.tool.toLowerCase())?.label ?? pass.tool) : null;
    return (
      <span className={styles.build}>
        <LoaderCircle size={14} aria-hidden="true" className={styles.spin} />
        Building{elsewhere ? ` ${elsewhere}` : ""}
        {tool && pass ? ` · ${tool} pass ${pass.n}` : ""} · {elapsed} s ·{" "}
        <button type="button" className={styles.stop} onClick={stopBuild}>
          Stop
        </button>
      </span>
    );
  }
  if (state === "never" || !finished) return <span className={styles.build}>Not built yet</span>;
  const f = finished;
  if (state === "built") {
    return (
      <span className={styles.build}>
        <CircleCheck size={14} aria-hidden="true" className={styles.ok} />
        Built at {clock(f.at)} in {seconds(f.durationMs)}
        {f.pages !== undefined ? ` · ${plural(f.pages, "page")}` : ""}
      </span>
    );
  }
  return (
    <span className={styles.build}>
      <CircleAlert size={14} aria-hidden="true" className={styles.bad} />
      Failed at {clock(f.at)} in {seconds(f.durationMs)}
      {f.errors > 0 ? ` · ${plural(f.errors, "error")}` : ""}
    </span>
  );
}

export function StatusBar({ engine, cursor, encoding, eol }: StatusBarProps) {
  const connection = useConnection((s) => s.state);
  const version = useProjects((s) => s.tex?.tools[engine]?.version);
  const label = ENGINES.find((e) => e.id === engine)?.label ?? engine;
  return (
    <footer className={styles.bar} role="contentinfo" aria-label="Status">
      {connection !== "connected" && (
        <span className={styles.lost}>
          <WifiOff size={14} aria-hidden="true" />
          Disconnected · reconnecting…
        </span>
      )}
      <BuildResult />
      <span className={styles.engine} title={version ?? undefined}>
        {label}
        {version ? ` · ${version}` : ""}
      </span>
      <span className={styles.spacer} />
      {cursor && (
        <span className={styles.number}>
          Ln {cursor.line}, Col {cursor.column}
        </span>
      )}
      {(encoding || eol) && <span>{[encoding, eol].filter(Boolean).join(" · ")}</span>}
    </footer>
  );
}
