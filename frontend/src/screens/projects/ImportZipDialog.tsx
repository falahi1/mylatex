import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../../api/client";
import { events } from "../../api/events";
import type { ImportOut, ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { Question } from "../editor/MoveFiles";
import { notify } from "../Notices";
import { errorText } from "./errors";
import { formatBytes } from "./format";
import { mainFileCandidates, MainFileStep, type RootCandidate } from "./MainFileStep";
import { nameProblem } from "./NewProjectDialog";
import styles from "./ProjectDialogs.module.css";

/** The ZIP's name without .zip, with what Windows refuses in a name (backend pathguard.py) replaced by "_". */
function suggestedName(fileName: string): string {
  return fileName
    .replace(/\.zip$/i, "")
    .replace(/[<>:"|?*\\/\u0000-\u001f]/g, "_")
    .trim()
    .replace(/\.$/, "_");
}

// ---- What went wrong ------------------------------------------------------------------------------

interface Problem {
  /** Where it is shown. */
  at: "name" | "location" | "form";
  text: string;
  /** Names from the ZIP. Anybody may have written them. */
  entries?: string[];
}

/** Why the backend refused the ZIP (zipcheck.py, importzip.py); null for a reason this version doesn't know. */
function refusalText(reason: string | undefined, limit: number | null): string | null {
  const size = limit === null ? "" : formatBytes(limit);
  switch (reason) {
    case "not_a_zip":
      return "This file isn't a ZIP.";
    case "damaged":
      return "The ZIP is damaged. Download it or make it again, then import that one.";
    case "too_large": // any of the three
      return `The ZIP is too large: the file, what it unpacks to or its list of files is over the limit${size && ` of ${size}`}.`;
    case "file_too_large":
      return `The ZIP holds a file that is too large.${size && ` The limit for one file is ${size}.`}`;
    case "too_many":
      return `The ZIP holds too many files and folders.${limit === null ? "" : ` The limit is ${limit.toLocaleString("en-US")}.`}`;
    case "ratio":
      return `The ZIP holds a file that unpacks to ${limit === null ? "far more than" : `more than ${limit} times`} its size, as ZIPs made to fill a disk do.`;
    case "bad_path":
      return "The ZIP holds a path that leads outside its folder or isn't valid.";
    case "bad_name":
      return "The ZIP holds a name that Windows can't use.";
    case "link":
      return "The ZIP holds a link or a special file. Only ordinary files and folders can be imported.";
    case "encrypted":
      return "The ZIP is protected with a password. Make one without a password, then import that one.";
    case "method":
      return "The ZIP is packed with a method MyLaTeX can't read. Make it again as an ordinary ZIP.";
    case "duplicate":
      return "The ZIP holds names that Windows can't tell apart.";
    case "path_too_long":
      return `A path would be ${limit === null ? "too long for Windows" : `longer than ${limit} characters`}. Use a shorter name or location.`;
    case "disk_space":
      return `There isn't enough disk space${size && `: ${size} must be free`}. Free some space, or choose another location.`;
    default:
      return null;
  }
}

function problemOf(e: unknown, name: string, where: string): Problem {
  if (!(e instanceof ApiError)) return { at: "form", text: errorText(e) };
  const detail = (e.detail ?? {}) as {
    reason?: string;
    project_id?: string;
    limit_bytes?: number;
    limit?: number | null;
    entries?: string[];
  };
  const message = e.message.replace(/\.$/, "");
  switch (e.code) {
    case "target_exists":
    case "path_outside_project":
      return { at: "name", text: nameProblem(e, name, where) };
    case "not_found":
      return { at: "location", text: `The folder ${where} doesn't exist. Choose another location.` };
    case "project_path_not_allowed": {
      if (detail.reason !== "overlaps_project") return { at: "location", text: `${message}. Choose another location.` };
      const known = useProjects.getState().projects.find((p) => p.id === detail.project_id);
      const what = known ? `${known.name}, which is already a project` : "a folder that is already a project";
      return { at: "location", text: `This location overlaps ${what}. Projects can't be inside each other. Choose another location.` };
    }
    case "file_locked":
      return {
        at: "location",
        text: "MyLaTeX couldn't write there: the folder is locked or not writable. Try again, or choose another location.",
      };
    case "import_busy":
      return { at: "form", text: "Another ZIP is being imported. Wait for it to finish, then try again." };
    case "import_cancelled": // not by this dialog, which no longer listens then: the backend is stopping
      return { at: "form", text: "The import was stopped, and nothing was imported. Try again." };
    case "file_too_large":
      return {
        at: "form",
        text: `The ZIP is too large.${detail.limit_bytes ? ` The limit is ${formatBytes(detail.limit_bytes)}.` : ""}`,
      };
    case "zip_refused":
      return { at: "form", text: refusalText(detail.reason, detail.limit ?? null) ?? e.message, entries: detail.entries };
    case "disk_full":
      return { at: "form", text: "There isn't enough disk space to import the ZIP. Free some space, then try again." };
    case "file_operation_failed":
      return { at: "form", text: `${message}. Try again, or choose another location.` };
    case "network": // it may have been lost after the import was complete
      return {
        at: "form",
        text: "The connection to MyLaTeX was lost during the import. Look for the project in the list before you try again.",
      };
    case "file_unreadable":
      return {
        at: "form",
        text: "The ZIP can't be read any more. It may have been moved, changed or deleted, or be only in the cloud. Close this and choose it again.",
      };
    default:
      return { at: "form", text: e.message };
  }
}

// ---- Running --------------------------------------------------------------------------------------

/** One request, while its answer is awaited. */
interface Run {
  id: string;
  stop: AbortController;
  /** The name sent, which the backend stores as it is. */
  name: string;
  /** The projects listed when it started; null if the list had not been read yet. */
  known: Set<string> | null;
}

/** The import started last in this window. */
let latest: Run | null = null;

/** Waits before each look at the list: a folder that got its name just before the cancel may be registered seconds later. */
const LOOK_AFTER_MS = [0, 1500, 3500];

/**
 * Stops an import. The route tells the backend, the abort drops the connection: only that stops a stalled upload at once.
 * One that already has its final folder is complete. This window no longer hears so, and only the list can tell: by the
 * name, since the backend resolves the path. Once another import has started, the list is reloaded but nothing is told.
 */
async function cancelImport(run: Run) {
  const told = api.post(`/projects/import-zip/${run.id}/cancel`).catch(() => {});
  run.stop.abort();
  await told;
  for (const wait of LOOK_AFTER_MS) {
    if (wait) await new Promise((r) => setTimeout(r, wait));
    await useProjects.getState().load().catch(() => {});
    if (latest !== run || !run.known) continue;
    const made = useProjects.getState().projects.find((p) => !run.known?.has(p.id) && p.name === run.name);
    if (made) {
      notify({ text: `The import had already finished. ${made.name} is in the project list.` });
      return;
    }
  }
}

interface Progress {
  stage: "uploading" | "checking" | "unpacking" | "opening";
  /** 0 to 100; null when there is nothing to measure. */
  percent: number | null;
}
const STAGE_TEXT: Record<Progress["stage"], string> = {
  uploading: "Uploading…",
  checking: "Checking the ZIP…",
  unpacking: "Unpacking…",
  opening: "Opening…",
};
const percentOf = (done: number, total: number) => (total > 0 ? Math.min(100, Math.floor((100 * done) / total)) : null);

/** Always there, so that a screen reader hears each stage; the figures stay out of what is read aloud. */
function ProgressLine({ progress }: { progress: Progress | null }) {
  const percent = progress?.percent ?? null;
  return (
    <div>
      <div className={progress ? styles.stage : undefined}>
        <span role="status">{progress && STAGE_TEXT[progress.stage]}</span>
        {percent !== null && <span className={styles.percent}>{percent}%</span>}
      </div>
      {progress && (
        <div className={styles.bar} role="progressbar" aria-label="Import" aria-valuenow={percent ?? undefined}>
          <div
            className={percent === null ? `${styles.fill} ${styles.unknown}` : styles.fill}
            style={percent === null ? undefined : { width: `${percent}%` }}
          />
        </div>
      )}
    </div>
  );
}

// ---- The dialog -----------------------------------------------------------------------------------

type Stage = { kind: "form" } | { kind: "no_tex" } | { kind: "main"; project: ProjectOut; candidates: RootCandidate[] };

interface Props {
  file: File;
  onClose: () => void;
  onOpened: (project: ProjectOut) => void;
}

/** Imports one ZIP as a new project. Closing it, or taking it away, while the import runs cancels the import. */
export function ImportZipDialog({ file, onClose, onOpened }: Props) {
  const uid = useId();
  const defaultDir = useSettings((s) => s.values["general.default_project_dir"]?.value) as string | undefined;
  const [stage, setStage] = useState<Stage>({ kind: "form" });
  const [name, setName] = useState(() => suggestedName(file.name));
  const [location, setLocation] = useState(defaultDir ?? "");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [picking, setPicking] = useState(false);
  const busy = useRef(false); // from Import until its end; a second click comes before the button is drawn disabled
  const run = useRef<Run | null>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const locationInput = useRef<HTMLInputElement>(null);
  const problemText = useRef<HTMLParagraphElement>(null);

  const trimmed = name.trim();
  const where = location.trim();
  const running = progress !== null;
  const imported = progress?.stage === "opening";
  const canImport = trimmed !== "" && where !== "" && !running && !picking;

  useEffect(
    () =>
      events.subscribe("import.progress", (e) => {
        if (e.import_id === run.current?.id) setProgress({ stage: "unpacking", percent: percentOf(e.done_bytes, e.total_bytes) });
      }),
    [],
  );

  function cancelRun() {
    const now = run.current;
    run.current = null;
    if (now) void cancelImport(now);
  }
  useEffect(() => cancelRun, []);

  // Leaving the page drops the connection, which cancels the import: ask first.
  useEffect(() => {
    if (!running) return;
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [running]);

  useEffect(() => {
    if (!problem) return;
    if (problem.at === "name") nameInput.current?.focus();
    else if (problem.at === "location") locationInput.current?.focus();
    problemText.current?.scrollIntoView?.({ block: "nearest" });
  }, [problem]);

  async function send(confirmNoTex: boolean) {
    if (busy.current) return;
    busy.current = true;
    const { loaded, projects } = useProjects.getState();
    const mine: Run = {
      id: crypto.randomUUID(),
      stop: new AbortController(),
      name: trimmed,
      known: loaded ? new Set(projects.map((p) => p.id)) : null,
    };
    run.current = latest = mine;
    setProblem(null);
    setProgress({ stage: "uploading", percent: 0 });
    try {
      const query = [
        `parent_path=${encodeURIComponent(where)}`,
        `name=${encodeURIComponent(trimmed)}`,
        `import_id=${mine.id}`,
        `confirm_no_tex=${confirmNoTex}`,
      ].join("&");
      const made = await api.postFile<ImportOut>(`/projects/import-zip?${query}`, file, mine.stop.signal, (sent, total) =>
        // The news of unpacking may overtake the last of the upload.
        setProgress((p) =>
          p?.stage !== "uploading" ? p : sent < total ? { stage: "uploading", percent: percentOf(sent, total) } : { stage: "checking", percent: null },
        ),
      );
      if (run.current !== mine) return; // cancelled: cancelImport looks for the project
      run.current = null;
      setProgress({ stage: "opening", percent: null });
      if (made.guessed_name !== null) {
        // Isolated (U+2068, U+2069), so that a right-to-left name can't reorder the sentence.
        notify({ text: `Some names in the ZIP may look wrong, for example \u2068${made.guessed_name}\u2069`, persistent: true });
      }
      void useProjects.getState().load().catch(() => {}); // no event tells of an import
      const candidates = await mainFileCandidates(made.project);
      if (candidates.length > 1) setStage({ kind: "main", project: made.project, candidates });
      else onOpened(made.project);
    } catch (e) {
      if (run.current !== mine) return;
      run.current = null;
      setProgress(null);
      if (e instanceof ApiError && e.code === "no_tex_files") {
        setStage({ kind: "no_tex" });
      } else {
        setStage({ kind: "form" });
        setProblem(problemOf(e, trimmed, where));
      }
    } finally {
      busy.current = false;
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (canImport) void send(false);
  }

  async function change() {
    setPicking(true);
    setProblem(null);
    try {
      const r = await api.post<{ path: string | null }>("/dialog/folder", {
        initial: where || null,
        title: "Choose a folder for the project",
      });
      if (r.path) setLocation(r.path.replace(/\//g, "\\"));
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "dialog_busy")) setProblem({ at: "form", text: errorText(e) });
    } finally {
      setPicking(false);
    }
  }

  /** Closing while Change… is waiting closes the Windows dialog too, so it isn't left on screen. */
  function close() {
    if (picking) api.post("/dialog/folder/cancel").catch(() => {});
    cancelRun();
    onClose();
  }

  // Each question is a dialog of its own, kept from the second half of a double click on the button before it.
  if (stage.kind === "main") {
    return (
      <Question key="main">
        <MainFileStep project={stage.project} candidates={stage.candidates} onClose={onClose} onOpened={onOpened} />
      </Question>
    );
  }

  const cancel = (
    <Button onClick={close} disabled={imported}>
      Cancel
    </Button>
  );

  if (stage.kind === "no_tex") {
    return (
      <Question key="no_tex">
        <Dialog
          title="This ZIP has no .tex files. Import anyway?"
          open
          onClose={close}
          closable={!imported}
          footer={
            <>
              {cancel}
              <Button variant="primary" disabled={running} onClick={() => void send(true)}>
                Import anyway
              </Button>
            </>
          }
        >
          <p className={styles.p}>
            <span className={styles.path}>{file.name}</span> doesn't look like a LaTeX project. You can still import it and
            add files later.
          </p>
          <ProgressLine progress={progress} />
        </Dialog>
      </Question>
    );
  }

  const formId = `${uid}-form`;
  const nameId = `${uid}-name`;
  const locationId = `${uid}-loc`;
  const errId = `${uid}-error`;
  const problemLine = problem && (
    <p id={errId} ref={problemText} className={styles.error} role="alert">
      {problem.text}
    </p>
  );
  const fieldProps = (at: Problem["at"]) => ({
    className: styles.input,
    disabled: running,
    autoComplete: "off",
    spellCheck: false,
    "aria-invalid": problem?.at === at ? true : undefined,
    "aria-describedby": problem?.at === at ? errId : undefined,
  });

  return (
    <Dialog
      title="Import ZIP"
      open
      onClose={close}
      closable={!imported}
      footer={
        <>
          {cancel}
          <Button variant="primary" type="submit" form={formId} disabled={!canImport}>
            Import
          </Button>
        </>
      }
    >
      <form id={formId} className={styles.form} onSubmit={submit}>
        <div className={styles.field}>
          <span className={styles.label}>File</span>
          <div>
            <span className={styles.path}>{file.name}</span> <span className={styles.hint}>({formatBytes(file.size)})</span>
          </div>
        </div>

        <div className={styles.field}>
          <label className={styles.label} htmlFor={nameId}>
            Name
          </label>
          <input
            {...fieldProps("name")}
            id={nameId}
            ref={nameInput}
            name="project_name"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setProblem(null);
            }}
          />
          {problem?.at === "name" && problemLine}
        </div>

        <div className={styles.field}>
          <label className={styles.label} htmlFor={locationId}>
            Location
          </label>
          <div className={styles.row}>
            <input
              {...fieldProps("location")}
              id={locationId}
              ref={locationInput}
              name="project_location"
              value={location}
              onChange={(e) => {
                setLocation(e.target.value);
                setProblem(null);
              }}
            />
            <Button onClick={() => void change()} disabled={running || picking}>
              Change…
            </Button>
          </div>
          {problem?.at === "location" && problemLine}
        </div>

        <div>
          <p className={styles.note}>
            The project opens as Restricted: it can't run shell commands or its own latexmkrc until you trust it.
          </p>
          <ProgressLine progress={progress} />
        </div>
        {problem?.at === "form" && problemLine}
        {problem?.entries && problem.entries.length > 0 && (
          // In the tab order, so that the arrow keys can scroll it.
          <ul className={styles.names} aria-label="Names in the ZIP" tabIndex={0}>
            {problem.entries.map((n, i) => (
              <li key={i}>
                <bdi>{n}</bdi>
              </li>
            ))}
          </ul>
        )}
      </form>
    </Dialog>
  );
}
