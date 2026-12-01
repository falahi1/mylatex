import { EditorView } from "@codemirror/view";
import { History } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useEditor } from "../../stores/editor";
import { message, nameOf } from "../../stores/editorShared";
import { useSettings } from "../../stores/settings";
import { focusEditor } from "./CodeEditor";
import { readOnlyLatex, syncWrap } from "./latex";
import { draftTime, RecoveryHeader } from "./RecoveryHeader";
import editorStyles from "./EditorScreen.module.css";
import styles from "./Recovery.module.css";

/** One old version, read-only, in the editor's look. */
function OldText({ text, label }: { text: string; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const view = new EditorView({ doc: text, extensions: readOnlyLatex(label), parent: host.current! });
    const stop = useSettings.subscribe(() => syncWrap(view));
    return () => {
      stop();
      view.destroy();
    };
  }, [text, label]);
  return <div ref={host} className={editorStyles.code} />;
}

/** "today 13:40", "yesterday 17:42", "3 Nov 21:15". */
function savedBefore(iso: string): string {
  const t = new Date(iso);
  const today = !Number.isNaN(t.getTime()) && t.toDateString() === new Date().toDateString();
  return today ? `today ${draftTime(iso)}` : draftTime(iso);
}

/** Spec 9 file history: an old version of the file, read-only. Restoring it saves it as a new version. */
export function HistoryView({ path }: { path: string }) {
  const shown = useEditor((s) => s.tabs.find((t) => t.path === path)?.history);
  const unsaved = useEditor((s) => s.tabs.find((t) => t.path === path)?.unsaved ?? false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState("");
  const headingId = useId();
  const name = nameOf(path);
  if (!shown) return null;

  /** The editor shows the current text again and takes the focus (this view, and its button, go). */
  function back() {
    flushSync(() => useEditor.getState().leaveHistory(path));
    focusEditor();
  }

  async function restore() {
    setAsking(false);
    setBusy(true);
    setError(null);
    try {
      await useEditor.getState().restoreVersion(path);
    } catch (e) {
      setError(`Couldn't restore this version: ${message(e)}. Nothing was changed.`);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(shown!.text);
      setCopied("Copied to the clipboard");
    } catch {
      setCopied("Couldn't copy to the clipboard.");
    }
  }

  return (
    <div className={styles.view} role="region" aria-labelledby={headingId}>
      <RecoveryHeader icon={History} headingId={headingId} title={`Viewing ${name} as saved before ${savedBefore(shown.createdAt)}`}>
        This version is read-only. Restoring it saves it as a new version, so you can undo it.
      </RecoveryHeader>
      <div className={styles.actions}>
        <Button variant="primary" disabled={busy} onClick={() => (unsaved ? setAsking(true) : void restore())}>
          Restore this version
        </Button>
        <Button onClick={() => void copy()}>Copy text</Button>
        <Button disabled={busy} onClick={back}>
          Back to current
        </Button>
        <span role="status" className={styles.hint}>
          {copied}
        </span>
      </div>
      {error && (
        <Banner kind="error" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      )}
      <OldText text={shown.text} label={`Earlier version of ${name}`} />
      <Dialog
        title="Restore this version"
        open={asking}
        onClose={() => setAsking(false)}
        footer={
          <>
            <Button onClick={() => setAsking(false)}>Cancel</Button>
            <Button variant="primary" onClick={() => void restore()}>
              Restore anyway
            </Button>
          </>
        }
      >
        <p className={styles.p}>
          Your unsaved edits stay as a draft. {name} on disk becomes the old version, and the version it replaces is kept in History.
        </p>
      </Dialog>
    </div>
  );
}
