import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { errorText, joinPath } from "./errors";
import { fileCount, formatBytes } from "./format";
import styles from "./ProjectDialogs.module.css";

interface ManageProps {
  project: ProjectOut;
  /** Called when the dialog is finished, whether it was cancelled or the work was done. */
  onDone: () => void;
}

function parentOf(path: string): string {
  return path.replace(/[\\/][^\\/]*$/, "");
}

/** Paths of the project's unsaved drafts; null while loading. */
function useDrafts(id: string): { files: string[] | null; failed: boolean; reload: () => void } {
  const [files, setFiles] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    api
      .get<{ path: string }[]>(`/projects/${id}/drafts`)
      .then((d) => {
        if (!live) return;
        setFiles(d.map((x) => x.path));
        setFailed(false);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [id, tick]);
  return { files, failed, reload: () => setTick((t) => t + 1) };
}

export function RenameDialog({ project, onDone }: ManageProps) {
  const uid = useId();
  const [name, setName] = useState(project.name);
  const [nameError, setNameError] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const trimmed = name.trim();
  const canRename = trimmed !== "" && trimmed !== project.name && !busy;
  const folder = parentOf(project.path);

  useEffect(() => input.current?.select(), []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!canRename) return;
    setBusy(true);
    setNameError(null);
    setRefused(null);
    try {
      await useProjects.getState().rename(project.id, trimmed);
      onDone();
    } catch (err) {
      if (err instanceof ApiError && err.code === "file_locked") {
        const reason = (err.detail as { reason?: string } | null)?.reason;
        // The build folder moves with the name; only a PDF viewer holding its PDF can lock it.
        setRefused(
          reason === "output_locked"
            ? "Nothing was renamed. The project's PDF is open in another program. Close it, then try again."
            : `Nothing was renamed. ${project.path} is in use by another program. Close it (an editor, an Explorer window or a PDF viewer showing it), then try again.`,
        );
      } else if (err instanceof ApiError && err.code === "conflict") {
        setRefused(
          "Nothing was renamed. A build of this project is running or queued. Rename waits for the build to finish, or press Stop in the project and try again.",
        );
      } else if (err instanceof ApiError && err.code === "target_exists") {
        setNameError(`A folder named "${trimmed}" already exists in ${folder}. Choose another name.`);
        input.current?.focus();
      } else if (err instanceof ApiError && err.status >= 400 && err.status < 500 && err.code !== "not_found") {
        setNameError("That name can't be used for a folder. Avoid \\ / : * ? \" < > | and a name that ends in a dot or space.");
        input.current?.focus();
      } else {
        setRefused(`Nothing was renamed. ${errorText(err)}`);
      }
    } finally {
      setBusy(false);
    }
  }

  const formId = `${uid}-form`;
  const nameId = `${uid}-name`;
  const errId = `${uid}-error`;
  const newName = trimmed || "name";
  return (
    <Dialog
      title="Rename project"
      open
      onClose={onDone}
      footer={
        <>
          <Button onClick={onDone}>Cancel</Button>
          <Button variant="primary" type="submit" form={formId} disabled={!canRename}>
            Rename
          </Button>
        </>
      }
    >
      <form id={formId} className={styles.form} onSubmit={submit}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor={nameId}>
            New name
          </label>
          <input
            id={nameId}
            ref={input}
            name="project_name"
            className={styles.input}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setNameError(null);
            }}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={nameError ? true : undefined}
            aria-describedby={nameError ? errId : undefined}
          />
          {nameError && (
            <p id={errId} className={styles.error} role="alert">
              {nameError}
            </p>
          )}
        </div>
        <dl className={styles.compare}>
          <dt>Folder</dt>
          <dd>
            <span className={styles.side}>
              <span className={styles.tag}>Before</span>
              <span className={styles.before}>{project.path}</span>
            </span>
            <span className={styles.side}>
              <span className={styles.tag}>After</span>
              <span>{joinPath(folder, newName)}</span>
            </span>
          </dd>
          <dt>Name in the app</dt>
          <dd>
            <span className={styles.side}>
              <span className={styles.tag}>Before</span>
              <span className={styles.before}>{project.name}</span>
            </span>
            <span className={styles.side}>
              <span className={styles.tag}>After</span>
              <span>{newName}</span>
            </span>
          </dd>
        </dl>
        <p className={styles.note}>Drafts and history come along. If anything is locked, nothing changes.</p>
        {refused && (
          <p className={styles.error} role="alert">
            {refused}
          </p>
        )}
      </form>
    </Dialog>
  );
}

interface DraftGateProps {
  files: string[];
  checked: boolean;
  onChange: (on: boolean) => void;
}

function DraftGate({ files, checked, onChange }: DraftGateProps) {
  return (
    <>
      <div className={styles.warning} role="group" aria-label="Unsaved drafts">
        <strong>{files.length === 1 ? "This project has an unsaved draft:" : "This project has unsaved drafts:"}</strong>
        <ul className={styles.files}>
          {files.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
      </div>
      <label className={styles.tick}>
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        <span>{files.length === 1 ? "Discard the unsaved draft and remove" : "Discard the unsaved drafts and remove"}</span>
      </label>
    </>
  );
}

export function RemoveDialog({ project, onDone }: ManageProps) {
  const drafts = useDrafts(project.id);
  const [discard, setDiscard] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const has = (drafts.files?.length ?? 0) > 0;

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await useProjects.getState().remove(project.id, "forget", discard);
      onDone();
    } catch (err) {
      if (err instanceof ApiError && err.code === "has_drafts") {
        drafts.reload();
        setError("Unsaved drafts appeared. Nothing was removed.");
      } else {
        setError(`Nothing was removed. ${errorText(err)}`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function openInstead() {
    try {
      await useProjects.getState().openInWindow(project.id, false);
      onDone();
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <Dialog
      title="Remove from list"
      open
      onClose={onDone}
      initialFocus={cancel}
      footer={
        <>
          {has && !project.missing && (
            <Button variant="ghost" onClick={openInstead}>
              Open project
            </Button>
          )}
          <Button ref={cancel} onClick={onDone}>
            Cancel
          </Button>
          <Button variant="danger" onClick={remove} disabled={drafts.files === null || busy || (has && !discard)}>
            Remove from list
          </Button>
        </>
      }
    >
      <p className={styles.p}>
        Your files stay where they are. <strong>{project.name}</strong> only disappears from this list; you can open the
        folder again later.
      </p>
      {has && drafts.files && <DraftGate files={drafts.files} checked={discard} onChange={setDiscard} />}
      {drafts.failed && (
        <p className={styles.error} role="alert">
          Could not check for unsaved drafts.
        </p>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

export function DeleteDialog({ project, onDone }: ManageProps) {
  const drafts = useDrafts(project.id);
  const [stats, setStats] = useState<{ file_count: number; total_bytes: number } | null>(null);
  const [statsFailed, setStatsFailed] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const has = (drafts.files?.length ?? 0) > 0;

  useEffect(() => {
    let live = true;
    api
      .get<{ file_count: number; total_bytes: number }>(`/projects/${project.id}/stats`)
      .then((s) => live && setStats(s))
      .catch(() => live && setStatsFailed(true));
    return () => {
      live = false;
    };
  }, [project.id]);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await useProjects.getState().remove(project.id, "delete", discard);
      onDone();
    } catch (err) {
      if (err instanceof ApiError && err.code === "has_drafts") {
        drafts.reload();
        setError("Unsaved drafts appeared. Nothing was deleted.");
      } else if (err instanceof ApiError && err.code === "trash_unavailable") {
        setError(
          "Nothing was deleted. The Recycle Bin is not available on this drive, so the project was not moved. Delete the folder yourself in Explorer if you want it gone, then use Remove from list.",
        );
      } else if (err instanceof ApiError && err.code === "file_locked") {
        setError("Nothing was deleted. A file in the project is in use by another program. Close it and try again.");
      } else {
        setError(`Nothing was deleted. ${errorText(err)}`);
      }
    } finally {
      setBusy(false);
    }
  }

  const size = stats ? `${fileCount(stats.file_count)}, ${formatBytes(stats.total_bytes)}` : statsFailed ? "Size unknown" : "Counting files…";
  return (
    <Dialog
      title="Delete project"
      open
      onClose={onDone}
      initialFocus={cancel}
      footer={
        <>
          <Button ref={cancel} onClick={onDone}>
            Cancel
          </Button>
          <Button variant="danger" onClick={remove} disabled={drafts.files === null || busy || (has && !discard)}>
            Move to Recycle Bin
          </Button>
        </>
      }
    >
      <p className={styles.p}>
        <strong>{project.name}</strong> will go to the Recycle Bin, and you can restore it from there.
      </p>
      <dl className={styles.compare}>
        <dt>Project folder</dt>
        <dd>
          <span>{project.path}</span>
          <span className={styles.note}>{size}. Goes to the Recycle Bin.</span>
        </dd>
      </dl>
      <p className={styles.note}>Its build files are cleared.</p>
      {has && drafts.files && (
        <div className={styles.afterList}>
          <DraftGate files={drafts.files} checked={discard} onChange={setDiscard} />
        </div>
      )}
      {drafts.failed && (
        <p className={styles.error} role="alert">
          Could not check for unsaved drafts.
        </p>
      )}
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}
