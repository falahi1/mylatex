import { FileX } from "lucide-react";
import { useId, useState } from "react";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useEditor } from "../../stores/editor";
import { message, nameOf } from "../../stores/editorShared";
import { draftTime, RecoveryHeader } from "./RecoveryHeader";
import { SaveCopyDialog } from "./SaveCopyDialog";
import styles from "./Recovery.module.css";

/** Spec 9 file_deleted: the file went while you had its text open. Your text stays below, in the editor. */
export function DeletedFileView({ path }: { path: string }) {
  const unsaved = useEditor((s) => s.tabs.find((t) => t.path === path)?.unsaved ?? false);
  const draftAt = useEditor((s) => s.tabs.find((t) => t.path === path)?.draftAt ?? null);
  const [dialog, setDialog] = useState<"save-as" | "discard" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const headingId = useId();
  const name = nameOf(path);

  async function run(job: () => Promise<unknown>, failure: string) {
    setBusy(true);
    setError(null);
    try {
      await job();
    } catch (e) {
      setError(`${failure}: ${message(e)}. Your text is kept.`);
    } finally {
      setBusy(false);
    }
  }

  const editor = () => useEditor.getState();

  return (
    <div role="region" aria-labelledby={headingId}>
      <RecoveryHeader icon={FileX} headingId={headingId} title={`${name} no longer exists`}>
        It was deleted or moved{unsaved ? " while you had unsaved edits in it" : ""}
        {draftAt ? ` (draft from ${draftTime(draftAt)})` : ""}. Your text is below.
      </RecoveryHeader>
      <div className={styles.actions}>
        <Button variant="primary" disabled={busy} onClick={() => void run(() => editor().recreate(path), `Couldn't recreate ${name}`)}>
          Recreate the file
        </Button>
        <Button disabled={busy} onClick={() => setDialog("save-as")}>
          Save as…
        </Button>
        {unsaved ? (
          <Button variant="danger" disabled={busy} onClick={() => setDialog("discard")}>
            Discard draft…
          </Button>
        ) : (
          // No unsaved edits, so no draft: the tab just closes.
          <Button disabled={busy} onClick={() => editor().close(path)}>
            Close
          </Button>
        )}
      </div>
      {error && (
        <Banner kind="error" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      )}
      {dialog === "save-as" && (
        <SaveCopyDialog
          title="Save as"
          confirmLabel="Save"
          path={path}
          defaultName={name}
          onClose={() => setDialog(null)}
          onSaved={(target) => {
            setDialog(null);
            // The new file opens first; only then do the old tab and its draft go.
            void run(async () => {
              if (target === path) return editor().takeFile(path); // saved under its own name: the tab takes the new file
              await editor().open(target);
              if (editor().tabs.some((t) => t.path === target)) await editor().discardDraft(path);
            }, `Couldn't finish saving ${name}`);
          }}
        />
      )}
      <Dialog
        title="Discard draft"
        open={dialog === "discard"}
        onClose={() => setDialog(null)}
        footer={
          <>
            <Button onClick={() => setDialog(null)}>Cancel</Button>
            <Button
              variant="danger"
              onClick={() => {
                setDialog(null);
                void run(() => editor().discardDraft(path), "Couldn't discard the draft");
              }}
            >
              Discard draft
            </Button>
          </>
        }
      >
        <p className={styles.p}>Your unsaved text of {name} will be deleted, and its tab closes. This can't be undone.</p>
      </Dialog>
    </div>
  );
}
