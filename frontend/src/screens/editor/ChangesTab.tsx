import { useEffect, useRef, useState } from "react";
import { colourOf, useAgent, type AgentChange } from "../../agent/store";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useEditor } from "../../stores/editor";
import { nameOf } from "../../stores/editorShared";
import styles from "./ChangesTab.module.css";

/** "40–41", or "40" for a single line. */
const linesOf = (c: AgentChange) => (c.end_line > c.start_line ? `${c.start_line}–${c.end_line}` : `${c.start_line}`);

/** Pending changes in runs of the same file, files in the order their oldest change came. */
function byFile(changes: AgentChange[]): { path: string; changes: AgentChange[] }[] {
  const groups = new Map<string, AgentChange[]>();
  for (const c of changes) groups.set(c.path, [...(groups.get(c.path) ?? []), c]);
  return [...groups].map(([path, list]) => ({ path, changes: list }));
}

/** The Changes tab of the bottom panel's tab list (EditorScreen): where focus goes when no row is left. */
const focusHeading = () => document.getElementById("bottom-tab-changes")?.focus();

/** Spec 6.5: the bottom panel's Changes tab: every pending change by an AI agent, to keep or undo. */
export function ChangesTab() {
  const changes = useAgent((s) => s.changes);
  const [asking, setAsking] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  /** After Keep or Undo on a row: the row that takes its place gets focus once it has gone (null: none is left). */
  const after = useRef<{ gone: string; next: string | null } | null>(null);
  const none = changes.length === 0;
  const groups = byFile(changes);
  const order = groups.flatMap((g) => g.changes.map((c) => c.id));

  useEffect(() => {
    const a = after.current;
    if (!a || changes.some((c) => c.id === a.gone)) return; // still there (pending, or refused): focus stays
    after.current = null;
    const next = (a.next && changes.some((c) => c.id === a.next) ? a.next : changes[0]?.id) ?? null;
    const keeps = [...(panel.current?.querySelectorAll<HTMLButtonElement>("button[data-keep]") ?? [])];
    const button = keeps.find((b) => b.dataset.keep === next);
    if (button) button.focus();
    else focusHeading();
  }, [changes]);

  const resolve = (id: string, act: () => Promise<boolean>) => {
    const i = order.indexOf(id);
    const mine = { gone: id, next: order[i + 1] ?? order[i - 1] ?? null };
    after.current = mine;
    // Refused: the change stays, so a later resolution of it elsewhere must not move focus here.
    void act().then((ok) => {
      if (!ok && after.current === mine) after.current = null;
    });
  };

  return (
    <div
      ref={panel}
      className={styles.panel}
      onBlur={(e) => {
        // Focus went somewhere outside the panel (the editor, say): it is not ours to move any more.
        if (e.relatedTarget instanceof Node && !e.currentTarget.contains(e.relatedTarget)) after.current = null;
      }}
    >
      <div className={styles.head}>
        <Button size="sm" disabled={none} onClick={() => void useAgent.getState().keepAll().then(focusHeading)}>
          Keep all
        </Button>
        <Button size="sm" disabled={none} onClick={() => setAsking(true)}>
          Undo all
        </Button>
      </div>
      {none ? (
        <p className={styles.empty}>No changes waiting. Changes by AI agents show here until you keep or undo them.</p>
      ) : (
        groups.map((g) => (
          <div key={g.path} role="group" aria-label={g.path} className={styles.group}>
            <h3 className={styles.file} title={g.path}>
              {g.path}
            </h3>
            <ul className={styles.rows}>
              {g.changes.map((c) => {
                const where = `${nameOf(c.path)} ${linesOf(c)}`;
                return (
                  <li key={c.id} className={styles.row}>
                    <button type="button" className={styles.jump} onClick={() => void useEditor.getState().goTo(c.path, c.start_line)}>
                      <span className={styles.chip} style={{ color: colourOf(c.colour) }} translate="no">
                        {c.label}
                      </span>
                      <span className={styles.text} title={c.reason}>
                        {where} · {c.reason}
                      </span>
                    </button>
                    <Button
                      size="sm"
                      data-keep={c.id}
                      aria-label={`Keep change by ${c.label} at ${where}`}
                      onClick={() => resolve(c.id, () => useAgent.getState().keep(c.id))}
                    >
                      Keep
                    </Button>
                    <Button size="sm" aria-label={`Undo change by ${c.label} at ${where}`} onClick={() => resolve(c.id, () => useAgent.getState().undo(c.id))}>
                      Undo
                    </Button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))
      )}
      <Dialog
        title="Undo all changes?"
        open={asking}
        onClose={() => setAsking(false)}
        initialFocus={cancel}
        footer={
          <>
            <Button ref={cancel} onClick={() => setAsking(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                setAsking(false);
                void useAgent.getState().undoAll().then(focusHeading);
              }}
            >
              Undo all
            </Button>
          </>
        }
      >
        <p className={styles.ask}>
          Undo all {changes.length} {changes.length === 1 ? "change" : "changes"} by AI agents? Your own edits stay.
        </p>
      </Dialog>
    </div>
  );
}
