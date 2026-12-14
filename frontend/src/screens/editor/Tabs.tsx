import { CircleAlert, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, type KeyboardEvent } from "react";
import { useEditor } from "../../stores/editor";
import { AgentPresence } from "./AgentPresence";
import styles from "./Tabs.module.css";

export const EDITOR_PANEL_ID = "editor-panel";
export const tabId = (path: string) => `tab-${encodeURIComponent(path)}`;

/** File name, plus the parent folder when another open file has the same name (spec 6.4). */
export function tabLabels(paths: string[], rootName: string): Map<string, { name: string; folder: string | null }> {
  const nameOf = (p: string) => p.slice(p.lastIndexOf("/") + 1);
  const count = new Map<string, number>();
  for (const p of paths) count.set(nameOf(p), (count.get(nameOf(p)) ?? 0) + 1);
  return new Map(
    paths.map((p) => {
      const name = nameOf(p);
      const cut = p.lastIndexOf("/");
      return [p, { name, folder: (count.get(name) ?? 0) > 1 ? (cut < 0 ? rootName : p.slice(0, cut)) : null }];
    }),
  );
}

interface TabsProps {
  /** The project's name, shown as the folder of a top-level file when one is needed. */
  rootName: string;
}

export function Tabs({ rootName }: TabsProps) {
  const tabs = useEditor((s) => s.tabs);
  const active = useEditor((s) => s.active);
  const list = useRef<HTMLDivElement>(null);
  const labels = tabLabels(
    tabs.map((t) => t.path),
    rootName,
  );

  // The active tab scrolls into view when the strip overflows.
  useEffect(() => {
    if (!active) return;
    list.current?.querySelector<HTMLElement>(`#${CSS.escape(tabId(active))}`)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [active]);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const at = tabs.findIndex((t) => t.path === active);
    const go = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (go === undefined || tabs.length === 0) return;
    e.preventDefault();
    const next = tabs[(go + tabs.length) % tabs.length].path;
    useEditor.getState().activate(next);
    list.current?.querySelector<HTMLElement>(`#${CSS.escape(tabId(next))}`)?.focus();
  }

  return (
    <div className={styles.bar}>
      <div ref={list} role="tablist" aria-label="Open files" className={styles.tabs} onKeyDown={onKeyDown}>
        {tabs.map((t) => {
          const label = labels.get(t.path)!;
          const selected = t.path === active;
          return (
            <div key={t.path} role="presentation" className={styles.tab} data-selected={selected || undefined}>
              <button
                type="button"
                role="tab"
                id={tabId(t.path)}
                aria-selected={selected}
                aria-controls={EDITOR_PANEL_ID}
                tabIndex={selected ? 0 : -1}
                title={t.path}
                className={styles.label}
                onClick={() => useEditor.getState().activate(t.path)}
                onMouseDown={(e) => e.button === 1 && e.preventDefault() /* no autoscroll on middle click */}
                onAuxClick={(e) => e.button === 1 && useEditor.getState().close(t.path)}
              >
                <span className={styles.name}>{label.name}</span>
                {label.folder !== null && <span className={styles.folder}>{label.folder}</span>}
                {(t.state === "conflict" || t.state === "deleted") && (
                  <span className={styles.decision}>
                    <TriangleAlert size={12} aria-hidden="true" />
                    needs a decision
                  </span>
                )}
                {t.state === "unchecked" && (
                  <>
                    <CircleAlert size={12} aria-hidden="true" className={styles.unchecked} />
                    <span className={styles.srOnly}>not checked for unsaved work</span>
                  </>
                )}
                {t.diskChanged && (
                  <>
                    <span title="Changed outside the app" className={styles.changed}>
                      <TriangleAlert size={12} aria-hidden="true" />
                    </span>
                    <span className={styles.srOnly}>changed outside the app</span>
                  </>
                )}
                {t.unsaved && (
                  <>
                    <span className={styles.dot} aria-hidden="true" />
                    <span className={styles.srOnly}>unsaved, draft kept</span>
                  </>
                )}
              </button>
              <button
                type="button"
                className={styles.close}
                aria-label={`Close ${label.name}`}
                title="Close"
                tabIndex={selected ? 0 : -1}
                onClick={() => useEditor.getState().close(t.path)}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          );
        })}
      </div>
      <AgentPresence />
    </div>
  );
}
