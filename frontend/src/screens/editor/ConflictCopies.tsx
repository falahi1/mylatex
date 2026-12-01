import { CircleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { message, query } from "../../stores/editorShared";
import { Merge } from "./ConflictView";
import recovery from "./Recovery.module.css";
import styles from "./ConflictCopies.module.css";

interface Copy {
  copy: string;
  original: string;
}

interface Props {
  projectId: string;
  copies: Copy[];
  /** The copy went to the Recycle Bin: the file tree should be read again. */
  onTrashed: () => void;
}

/** The same call the editor opens a file with (not /raw), so a file OneDrive can't fetch fails with its own message. */
const read = (projectId: string, path: string) =>
  api.get<{ content: string }>(`/projects/${projectId}/file?path=${query(path)}`).then((f) => f.content);

/** One notice per copy OneDrive kept next to a file; Compare opens the two texts, read-only. Dismissed for the session. */
export function ConflictCopies({ projectId, copies, onTrashed }: Props) {
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const [comparing, setComparing] = useState<Copy | null>(null);
  return (
    <>
      {copies
        .filter((c) => !dismissed.has(c.copy))
        .map((c) => (
          <Banner
            key={c.copy}
            kind="warning"
            action={{ label: "Compare…", onClick: () => setComparing(c) }}
            onDismiss={() => setDismissed((d) => new Set(d).add(c.copy))}
          >
            OneDrive kept a conflicting copy of {c.original} ({c.copy}).
          </Banner>
        ))}
      {comparing && (
        <CompareDialog
          projectId={projectId}
          copy={comparing}
          onClose={() => setComparing(null)}
          onTrashed={() => {
            setComparing(null);
            onTrashed();
          }}
        />
      )}
    </>
  );
}

function CompareDialog({ projectId, copy, onClose, onTrashed }: { projectId: string; copy: Copy; onClose: () => void; onTrashed: () => void }) {
  const [texts, setTexts] = useState<{ theirs: string; mine: string } | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [trashError, setTrashError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const close = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let live = true;
    Promise.all([read(projectId, copy.copy), read(projectId, copy.original)]).then(
      ([theirs, mine]) => live && setTexts({ theirs, mine }),
      (e: unknown) => live && setReadError(`Couldn't read the files: ${message(e)}`),
    );
    return () => {
      live = false;
    };
  }, [projectId, copy]);

  async function trash() {
    setBusy(true);
    setTrashError(null);
    try {
      await api.post(`/projects/${projectId}/file/trash`, { paths: [copy.copy] });
    } catch (e) {
      setTrashError(`Couldn't move ${copy.copy} to the Recycle Bin: ${message(e)}`);
      setBusy(false);
      return;
    }
    onTrashed();
  }

  const failure = readError ?? trashError;
  return (
    <Dialog
      title={`Compare ${copy.original} with OneDrive's copy`}
      open
      wide
      onClose={onClose}
      initialFocus={close}
      footer={
        <>
          <Button ref={close} onClick={onClose}>
            Close
          </Button>
          <Button variant="danger" disabled={busy || (!texts && !readError)} onClick={() => void trash()}>
            Move copy to Recycle Bin
          </Button>
        </>
      }
    >
      <div className={styles.compare}>
        {failure && (
          <p className={styles.error} role="alert">
            <CircleAlert size={14} aria-hidden="true" /> {failure}
          </p>
        )}
        {texts ? (
          <div className={styles.merge}>
            <div className={recovery.side}>
              <span className={recovery.sideName}>OneDrive's copy</span>
              <span>· {copy.copy}</span>
            </div>
            <div className={recovery.side}>
              <span className={recovery.sideName}>Your file</span>
              <span>· {copy.original}</span>
            </div>
            <Merge name={copy.original} mine={texts.theirs} disk={texts.mine} mineLabel="OneDrive's copy" diskLabel={copy.original} />
          </div>
        ) : (
          !readError && <p className={recovery.loading}>Reading both files…</p>
        )}
      </div>
    </Dialog>
  );
}
