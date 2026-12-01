import { api } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import styles from "./ProjectList.module.css";

/** The Windows folder dialog for Locate…; null when it was cancelled. */
export async function pickFolder(p: Pick<ProjectOut, "name">): Promise<string | null> {
  const r = await api.post<{ path: string | null }>("/dialog/folder", { title: `Locate ${p.name}` });
  return r.path;
}

interface LocateDialogProps {
  /** The folder the user picked; null while the dialog is closed. */
  located: string | null;
  onCancel: () => void;
  /** `same` is true for "Yes, the same project, moved". */
  onChoose: (same: boolean) => void;
}

export function LocateDialog({ located, onCancel, onChoose }: LocateDialogProps) {
  return (
    <Dialog
      title="Locate project"
      open={located !== null}
      onClose={onCancel}
      footer={
        <>
          <Button onClick={onCancel}>Cancel</Button>
          <Button onClick={() => onChoose(false)}>No</Button>
          <Button variant="primary" onClick={() => onChoose(true)}>
            Yes
          </Button>
        </>
      }
    >
      <p className={styles.path}>{located}</p>
      <p>
        <strong>Is this the same project, moved?</strong>
      </p>
      <p className={styles.hint}>
        Yes keeps the project's trust level. No treats the folder as a different project and sets it back to
        Restricted.
      </p>
    </Dialog>
  );
}
