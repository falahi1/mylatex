import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useEditor } from "../../stores/editor";
import { message, nameOf, query } from "../../stores/editorShared";
import { formatBytes } from "../projects/format";
import styles from "./History.module.css";

/** backend HistoryEntryOut (GET /projects/{id}/history?path=), newest first */
interface Entry {
  id: string;
  size: number;
  created_at: string;
}

const DAY_MS = 86_400_000;
const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

function dayLabel(t: Date, now: Date): string {
  const days = Math.round((startOfDay(now) - startOfDay(t)) / DAY_MS);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return t.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const clock = (t: Date, withSeconds: boolean) =>
  t.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", ...(withSeconds && { second: "2-digit" }), hourCycle: "h23" });

/** Two versions saved in the same minute would read alike, so those show seconds. */
const sameMinute = (a: string, b: string) => Math.floor(new Date(a).getTime() / 60_000) === Math.floor(new Date(b).getTime() / 60_000);

/** Entries (already newest first) in runs of the same day. */
function byDay(entries: Entry[], now = new Date()): { label: string; entries: Entry[] }[] {
  const groups: { label: string; entries: Entry[] }[] = [];
  for (const e of entries) {
    const label = dayLabel(new Date(e.created_at), now);
    const last = groups[groups.length - 1];
    if (last?.label === label) last.entries.push(e);
    else groups.push({ label, entries: [e] });
  }
  return groups;
}

/** The bottom panel's History tab: the active file as it is now, and the versions saved before each save. */
export function HistoryTab() {
  const projectId = useEditor((s) => s.projectId);
  const path = useEditor((s) => s.active);
  // A save or restore changes the base hash, and adds a version: read the list again.
  const baseHash = useEditor((s) => s.tabs.find((t) => t.path === s.active)?.baseHash);
  const tabState = useEditor((s) => s.tabs.find((t) => t.path === s.active)?.state);
  const viewing = useEditor((s) => s.tabs.find((t) => t.path === s.active)?.history?.entryId ?? null);
  const [list, setList] = useState<{ path: string; entries: Entry[] } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId || !path) return;
    let live = true;
    setFailure(null);
    api.get<Entry[]>(`/projects/${projectId}/history?path=${query(path)}`).then(
      (entries) => live && setList({ path, entries }),
      (e: unknown) => live && setFailure(`Couldn't read the saved versions of ${nameOf(path)}: ${message(e)}.`),
    );
    return () => {
      live = false;
    };
  }, [projectId, path, baseHash]);

  if (!path) return <p className={styles.note}>Open a file to see its earlier versions.</p>;
  if (failure) return <p className={styles.note}>{failure}</p>;
  if (list?.path !== path) return <p className={styles.note}>Reading the saved versions of {nameOf(path)}…</p>;
  if (list.entries.length === 0) {
    return <p className={styles.note}>No earlier versions of {nameOf(path)} yet. One is kept each time you save it.</p>;
  }

  const canView = tabState === "normal" || tabState === "history";
  return (
    <div className={styles.list}>
      <button
        type="button"
        className={styles.row}
        aria-current={viewing === null}
        disabled={!canView}
        onClick={() => useEditor.getState().leaveHistory(path)}
      >
        Current file
      </button>
      {byDay(list.entries).map((g) => (
        <section key={g.label}>
          <h3 className={styles.day}>{g.label}</h3>
          <ul className={styles.items}>
            {g.entries.map((e, i) => (
              <li key={e.id}>
                <button
                  type="button"
                  className={styles.row}
                  aria-current={viewing === e.id}
                  disabled={!canView}
                  onClick={() => void useEditor.getState().viewVersion(path, e.id)}
                >
                  <span className={styles.time}>{clock(new Date(e.created_at), (i > 0 && sameMinute(e.created_at, g.entries[i - 1].created_at)) || (i < g.entries.length - 1 && sameMinute(e.created_at, g.entries[i + 1].created_at)))}</span> <span className={styles.size}>{formatBytes(e.size)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
