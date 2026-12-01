import { useState } from "react";
import { ApiError } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import styles from "./TrustDialog.module.css";

export const TRUST_CHOICES = [
  {
    value: "restricted",
    title: "Restricted",
    text: "This project's latexmkrc isn't run and shell escape is off. The right choice for a folder you have just received.",
  },
  {
    value: "trusted",
    title: "Trusted",
    text: "This project's latexmkrc is run when you compile. Shell escape stays off.",
  },
  {
    value: "trusted_shell",
    title: "Trusted with shell escape",
    text: "Shell escape lets the document run programs on your computer. Only choose this for a document you wrote or fully trust.",
  },
] as const;

interface TrustDialogProps {
  project: ProjectOut;
  onClose: () => void;
}

export function TrustDialog({ project, onClose }: TrustDialogProps) {
  const [choice, setChoice] = useState(project.trust);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function apply() {
    setBusy(true);
    setError(null);
    try {
      await useProjects.getState().patchProject(project.id, { trust: choice });
      onClose();
    } catch (e) {
      setError(e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <Dialog
      title="Trust this project?"
      open
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={busy || choice === project.trust} onClick={() => void apply()}>
            Apply
          </Button>
        </>
      }
    >
      <p className={styles.intro}>
        A LaTeX project can ask your computer to run programs. Choose how far {project.name} may go.
      </p>
      <div className={styles.choices} role="radiogroup" aria-label="Trust level">
        {TRUST_CHOICES.map((c) => (
          <label key={c.value} className={styles.choice}>
            <input type="radio" name="trust" value={c.value} checked={choice === c.value} onChange={() => setChoice(c.value)} />
            <span className={styles.text}>
              <span className={styles.title}>{c.title}</span>
              <span className={`${styles.help} ${c.value === "trusted_shell" ? styles.warn : ""}`}>{c.text}</span>
            </span>
          </label>
        ))}
      </div>
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}
