import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { errorText } from "./errors";
import styles from "./ProjectDialogs.module.css";

interface RootCandidate {
  rel_path: string;
  score: number;
  reasons: string[];
}

type Stage =
  | { kind: "choosing" }
  | { kind: "no_tex"; path: string }
  | { kind: "overlap"; path: string; names: string[] }
  | { kind: "main"; project: ProjectOut; candidates: RootCandidate[] };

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

interface Props {
  onClose: () => void;
  onOpened: (project: ProjectOut) => void;
  /** A folder to open at once, as if pasted (`mylatex <folder>`); without it the Windows dialog opens. */
  initialPath?: string;
}

export function OpenFolderFlow({ onClose, onOpened, initialPath }: Props) {
  const uid = useId();
  const defaultDir = useSettings((s) => s.values["general.default_project_dir"]?.value) as string | undefined;
  const [stage, setStage] = useState<Stage>({ kind: "choosing" });
  const [waiting, setWaiting] = useState(false);
  const [typed, setTyped] = useState(initialPath ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [chosen, setChosen] = useState("");
  const started = useRef(false);
  const attempt = useRef(0); // a Windows dialog answer is ignored once a newer attempt exists
  const pickerOpen = useRef(false); // this window's Windows dialog is on screen
  const primary = useRef<HTMLButtonElement>(null);
  const firstRadio = useRef<HTMLInputElement>(null);

  async function openPath(path: string, confirmNoTex: boolean) {
    setBusy(true);
    setError(null);
    try {
      const project = await api.post<ProjectOut>("/projects/open", { path, confirm_no_tex: confirmNoTex });
      // With several candidates the backend makes no main file (spec 5.1), so the candidates come from the analysis.
      if (project.default_root === null) {
        // The project is open either way: without the analysis it opens with no main file, chosen later in the top bar.
        const found = await api.get<RootCandidate[]>(`/projects/${project.id}/analysis/roots`).catch(() => [] as RootCandidate[]);
        const candidates = [...found].sort((a, b) => b.score - a.score);
        if (candidates.length > 1) {
          setChosen(candidates[0].rel_path);
          setStage({ kind: "main", project, candidates });
          return;
        }
      }
      onOpened(project);
    } catch (e) {
      if (e instanceof ApiError && e.code === "no_tex_files") {
        setStage({ kind: "no_tex", path });
      } else if (e instanceof ApiError && e.code === "project_path_not_allowed" && isOverlap(e.detail)) {
        // The backend names one overlapping project by id; look its name up in the list.
        const id = e.detail.project_id;
        const known = useProjects.getState().projects.find((p) => p.id === id);
        setStage({ kind: "overlap", path, names: known ? [known.name] : [] });
      } else {
        setError(errorText(e));
      }
    } finally {
      setBusy(false);
    }
  }

  async function chooseInWindows() {
    const mine = ++attempt.current;
    setWaiting(true);
    setError(null);
    pickerOpen.current = true;
    try {
      const r = await api.post<{ path: string | null }>("/dialog/folder", {
        initial: defaultDir ?? null,
        title: "Choose a folder to open",
      });
      if (mine !== attempt.current) return;
      pickerOpen.current = false;
      if (r.path === null) {
        onClose();
        return;
      }
      setWaiting(false);
      await openPath(r.path.replace(/\//g, "\\"), false);
    } catch (e) {
      if (mine !== attempt.current) return;
      pickerOpen.current = false;
      // dialog_busy: a folder dialog is already open, so keep waiting for it.
      if (e instanceof ApiError && e.code === "dialog_busy") return;
      setWaiting(false);
      setError(errorText(e));
    }
  }

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (initialPath) void openPath(initialPath, false);
    else void chooseInWindows();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Dialog focuses the first control only when it opens; later stages move focus themselves.
  useEffect(() => {
    if (stage.kind !== "choosing") (primary.current ?? firstRadio.current)?.focus();
  }, [stage.kind]);

  /** Closes this window's Windows dialog, if it is still open; its late answer is ignored. */
  function closePicker() {
    attempt.current++;
    if (!pickerOpen.current) return;
    pickerOpen.current = false;
    api.post("/dialog/folder/cancel").catch(() => {});
  }

  function close() {
    closePicker();
    onClose();
  }

  function submitPasted(e: FormEvent) {
    e.preventDefault();
    const path = typed.trim();
    if (!path || busy) return;
    closePicker();
    setWaiting(false);
    void openPath(path, false);
  }

  function another() {
    setStage({ kind: "choosing" });
    void chooseInWindows();
  }

  async function finishMain() {
    if (stage.kind !== "main") return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.patch<ProjectOut>(`/projects/${stage.project.id}`, { default_root: chosen });
      onOpened(updated);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const pastedId = `${uid}-path`;

  if (stage.kind === "no_tex") {
    return (
      <Dialog
        title="This folder has no .tex files"
        open
        onClose={close}
        footer={
          <>
            <Button onClick={another}>Choose another folder</Button>
            <Button ref={primary} variant="primary" disabled={busy} onClick={() => void openPath(stage.path, true)}>
              Open anyway
            </Button>
          </>
        }
      >
        <p className={styles.p}>
          <span className={styles.path}>{stage.path}</span> doesn't look like a LaTeX project. You can still open it and
          add files later.
        </p>
        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}
      </Dialog>
    );
  }

  if (stage.kind === "overlap") {
    const list = stage.names.join(", ");
    return (
      <Dialog
        title="Can't open this folder"
        open
        onClose={close}
        footer={
          <>
            <Button onClick={close}>Close</Button>
            <Button ref={primary} variant="primary" onClick={another}>
              Choose another folder
            </Button>
          </>
        }
      >
        <p className={styles.p}>
          <span className={styles.path}>{stage.path}</span>{" "}
          {list ? (
            <>
              overlaps <strong>{list}</strong>, which {stage.names.length > 1 ? "are" : "is"} already{" "}
              {stage.names.length > 1 ? "projects" : "a project"}.
            </>
          ) : (
            "overlaps a folder that is already a project."
          )}{" "}
          Projects can't be inside each other.
        </p>
        <p className={styles.p}>
          Open one of the project folders instead, or pick a folder that isn't inside or around a project.
        </p>
      </Dialog>
    );
  }

  if (stage.kind === "main") {
    return (
      <Dialog
        title="Which file is the main file?"
        open
        onClose={close}
        footer={
          <>
            <Button onClick={close}>Cancel</Button>
            <Button variant="primary" disabled={busy} onClick={() => void finishMain()}>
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
          {stage.candidates.map((c, i) => (
            <label key={c.rel_path} className={styles.choice}>
              <input
                ref={i === 0 ? firstRadio : undefined}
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

  return (
    <Dialog
      title="Open folder"
      open
      onClose={close}
      footer={<Button onClick={close}>Cancel</Button>}
    >
      <div className={styles.form}>
        {waiting && (
          <div className={styles.waiting} role="status">
            <p className={styles.waitingTitle}>Choose a folder in the Windows dialog</p>
            <span className={styles.hint}>If you can't see it, it may be behind this window. Look in the taskbar.</span>
          </div>
        )}
        <form className={styles.field} onSubmit={submitPasted}>
          <label className={styles.label} htmlFor={pastedId}>
            Or paste a folder path
          </label>
          <div className={styles.row}>
            <input
              id={pastedId}
              className={styles.input}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              name="folder_path"
              placeholder="C:\Users\you\Documents\LaTeX\…"
              autoComplete="off"
              spellCheck={false}
            />
            <Button type="submit" disabled={typed.trim() === "" || busy}>
              Open
            </Button>
          </div>
        </form>
        {!waiting && !busy && (
          <div>
            <Button onClick={() => void chooseInWindows()}>Choose in Windows…</Button>
          </div>
        )}
        <p className={styles.note}>The folder stays where it is and starts Restricted.</p>
        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function isOverlap(detail: unknown): detail is { reason: "overlaps_project"; project_id: string } {
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { reason?: unknown }).reason === "overlaps_project" &&
    typeof (detail as { project_id?: unknown }).project_id === "string"
  );
}
