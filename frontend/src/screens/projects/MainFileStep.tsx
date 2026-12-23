import { useId, useState } from "react";
import { api } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { errorText } from "./errors";
import styles from "./ProjectDialogs.module.css";

export interface RootCandidate {
  rel_path: string;
  score: number;
  reasons: string[];
}

// backend/studio/analysis/roots.py reasons, in the order they are shown; unknown codes are skipped.
const REASON_WORDS: [string, string][] = [
  ["top_level", "top level"],
  ["named_after_folder", "named after the folder"],
  ["named_main", "named main"],
  ["named_by_magic_root", "named by a % !TEX root comment"],
  ["not_included", "not included by another file"],
];

function reasonText(reasons: string[]): string {
  const words = REASON_WORDS.filter(([code]) => reasons.includes(code)).map(([, w]) => w);
  const text = words.join(" · ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * What to choose the main file from, best first; empty if the project has one. With several candidates the backend makes
 * no main file (spec 5.1), so they come from the analysis. The project is open either way: without the analysis it opens
 * with no main file, chosen later in the top bar.
 */
export async function mainFileCandidates(project: ProjectOut): Promise<RootCandidate[]> {
  if (project.default_root !== null) return [];
  const found = await api.get<RootCandidate[]>(`/projects/${project.id}/analysis/roots`).catch(() => [] as RootCandidate[]);
  return [...found].sort((a, b) => b.score - a.score);
}

interface Props {
  project: ProjectOut;
  /** At least one, best first. */
  candidates: RootCandidate[];
  onClose: () => void;
  onOpened: (project: ProjectOut) => void;
}

/** Asks which file is the main file of a project that was just opened or imported. */
export function MainFileStep({ project, candidates, onClose, onOpened }: Props) {
  const uid = useId();
  const [chosen, setChosen] = useState(candidates[0].rel_path);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function finish() {
    setBusy(true);
    setError(null);
    try {
      onOpened(await api.patch<ProjectOut>(`/projects/${project.id}`, { default_root: chosen }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title="Which file is the main file?"
      open
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={busy} onClick={() => void finish()}>
            Open project
          </Button>
        </>
      }
    >
      <p className={styles.p}>
        Compile always builds the main file, whichever file you're editing. You can change it later from the toolbar or
        the file tree.
      </p>
      <fieldset className={styles.choices}>
        <legend>Main file</legend>
        {candidates.map((c) => (
          <label key={c.rel_path} className={styles.choice}>
            <input
              type="radio"
              name={`${uid}-main`}
              value={c.rel_path}
              checked={chosen === c.rel_path}
              onChange={() => setChosen(c.rel_path)}
            />
            <span className={styles.choiceText}>
              <span className={styles.choiceName}>{c.rel_path}</span>
              <span className={styles.hint}>{reasonText(c.reasons)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <p className={styles.note} style={{ marginTop: "var(--space-3)" }}>
        The project opens Restricted: its latexmkrc isn't run and shell escape is off until you trust it.
      </p>
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}
