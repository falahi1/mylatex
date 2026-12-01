import { CircleAlert } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useEditor } from "../../stores/editor";
import { message, nameOf } from "../../stores/editorShared";
import styles from "./Recovery.module.css";

/** "results (draft).tex" for "results.tex": the default name of "Save mine as a copy…". */
export function copyName(path: string): string {
  const name = nameOf(path);
  const dot = name.lastIndexOf(".");
  return dot > 0 ? `${name.slice(0, dot)} (draft)${name.slice(dot)}` : `${name} (draft)`;
}

interface Props {
  title: string;
  confirmLabel: string;
  /** The tab whose text is written. */
  path: string;
  defaultName: string;
  onClose: () => void;
  /** Called with the new file's path once it is written. */
  onSaved: (newPath: string) => void;
}

/** Asks a name in the tab's folder and writes the tab's text there as a new file; an existing file is never replaced. */
export function SaveCopyDialog({ title, confirmLabel, path, defaultName, onClose, onSaved }: Props) {
  const uid = useId();
  const [name, setName] = useState(defaultName);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cut = path.lastIndexOf("/");
  const folder = cut < 0 ? "" : path.slice(0, cut);
  const trimmed = name.trim();
  const badName = /[\\/]/.test(trimmed);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!trimmed || badName || busy) return;
    const target = folder ? `${folder}/${trimmed}` : trimmed;
    setBusy(true);
    setError(null);
    try {
      await useEditor.getState().saveCopy(path, target);
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "conflict"
          ? `A file named “${trimmed}” already exists here. Choose another name.`
          : `Couldn't save: ${message(err)}. Your text is still here; try again.`,
      );
      setBusy(false);
      return;
    }
    onSaved(target);
  }

  return (
    <Dialog
      title={title}
      open
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form={`${uid}-form`} variant="primary" disabled={!trimmed || badName || busy}>
            {busy ? "Saving…" : confirmLabel}
          </Button>
        </>
      }
    >
      <form id={`${uid}-form`} className={styles.form} onSubmit={submit}>
        <label htmlFor={`${uid}-name`} className={styles.label}>
          Name
        </label>
        <input
          id={`${uid}-name`}
          name="name"
          className={styles.input}
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={badName || error !== null}
          aria-describedby={`${uid}-where`}
        />
        <p id={`${uid}-where`} className={styles.note}>
          {folder ? `Saved in ${folder}/, as a new file.` : "Saved in the project folder, as a new file."}
        </p>
        {(badName || error) && (
          <p className={styles.error} role="alert">
            <CircleAlert size={14} aria-hidden="true" /> {badName ? "A name can't contain / or \\." : error}
          </p>
        )}
      </form>
    </Dialog>
  );
}
