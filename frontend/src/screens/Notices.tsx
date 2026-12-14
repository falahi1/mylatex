import { useEffect, useState } from "react";
import { create } from "zustand";
import { events } from "../api/events";
import { Button } from "../components/Button";
import { useProjects } from "../stores/projects";
import styles from "./Notices.module.css";

/** Spec 12: notices without a button fade after this long, counted from when the pointer leaves them. */
export const NOTICE_MS = 6000;
const FADE_MS = 400;

export interface NoticeInput {
  text: string;
  /** Extra lines under the text, e.g. one per failed file. */
  details?: string[];
  action?: { label: string; onClick: () => void };
  /** Stays until its Close button is pressed instead of fading. A notice with an action does so too. */
  persistent?: boolean;
}
interface NoticeItem extends NoticeInput {
  id: number;
}

export const useNotices = create<{ items: NoticeItem[] }>(() => ({ items: [] }));

let nextId = 0;

/** Shows a notice bottom right; any code can call it. */
export function notify(notice: NoticeInput) {
  useNotices.setState((s) => ({ items: [...s.items, { ...notice, id: ++nextId }] }));
}

function Notice({ item }: { item: NoticeItem }) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [fading, setFading] = useState(false);
  const held = hovered || focused;
  const sticky = item.persistent || item.action !== undefined;
  const close = () => useNotices.setState((s) => ({ items: s.items.filter((i) => i.id !== item.id) }));

  useEffect(() => {
    if (held || sticky) return;
    const fade = setTimeout(() => setFading(true), NOTICE_MS - FADE_MS);
    const gone = setTimeout(() => useNotices.setState((s) => ({ items: s.items.filter((i) => i.id !== item.id) })), NOTICE_MS);
    return () => {
      clearTimeout(fade);
      clearTimeout(gone);
      setFading(false);
    };
  }, [held, item.id, sticky]);

  return (
    <li
      className={`${styles.notice} ${fading ? styles.fading : ""}`}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      <div className={styles.text}>
        <p className={styles.line}>{item.text}</p>
        {item.details && (
          <ul className={styles.details}>
            {item.details.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        )}
      </div>
      {item.action && (
        <Button
          size="sm"
          onClick={() => {
            item.action!.onClick();
            close();
          }}
        >
          {item.action.label}
        </Button>
      )}
      {sticky && (
        <Button size="sm" variant="ghost" onClick={close}>
          Close
        </Button>
      )}
    </li>
  );
}

/** The always-present polite live region the notices appear in (spec 12 and 14). */
export function Notices() {
  const items = useNotices((s) => s.items);
  return (
    <div className={styles.region} role="status" aria-live="polite">
      {items.length > 0 && (
        <ul className={styles.list}>
          {items.map((i) => (
            <Notice key={i.id} item={i} />
          ))}
        </ul>
      )}
    </div>
  );
}

const isSuccess = (status: string) => status === "succeeded" || status === "succeeded_with_warnings";

// A build that ends in a project this window isn't showing (spec 12). Cancelled builds say nothing.
events.subscribe("build.finished", (e) => {
  const { current, projects, openInWindow } = useProjects.getState();
  if (e.project_id === current || e.status === "cancelled") return;
  const name = projects.find((p) => p.id === e.project_id)?.name ?? "A project";
  const errors = e.error_count > 0 ? `: ${e.error_count} ${e.error_count === 1 ? "error" : "errors"}` : "";
  notify({
    text: isSuccess(e.status) ? `${name} built in ${(e.duration_ms / 1000).toFixed(1)} s` : `${name} failed to build${errors}`,
    action: {
      label: "Switch to it",
      onClick: () =>
        void openInWindow(e.project_id, false).catch((err) =>
          notify({ text: err instanceof Error ? err.message : "Couldn't open the project." }),
        ),
    },
  });
});
