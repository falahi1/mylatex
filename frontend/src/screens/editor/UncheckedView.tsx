import { useState } from "react";
import { Banner } from "../../components/Banner";
import { useEditor } from "../../stores/editor";
import { message, nameOf } from "../../stores/editorShared";
import styles from "./Recovery.module.css";

/** The stored drafts couldn't be read when this tab opened: editing waits, so a keystroke can't overwrite a recovery copy. */
export function UncheckedView({ path }: { path: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const name = nameOf(path);

  async function retry() {
    setBusy(true);
    setError(null);
    try {
      await useEditor.getState().recheck(path);
    } catch (e) {
      setError(`It failed again: ${message(e)}.`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.view}>
      <Banner kind="error" action={{ label: busy ? "Checking…" : "Retry", onClick: () => void (busy || retry()) }}>
        Couldn't check {name} for unsaved work, so editing waits: a stored draft must not be overwritten.
        {error && ` ${error}`}
      </Banner>
    </div>
  );
}
