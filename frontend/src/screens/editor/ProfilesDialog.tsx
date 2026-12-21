import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../../api/client";
import type { ProfileOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { ENGINES } from "./useEngine";
import styles from "./ProfilesDialog.module.css";

interface ProfilesDialogProps {
  projectId: string;
  /** The main file whose profiles are edited. */
  rootId: string;
  onClose: () => void;
}

type FieldName = "name" | "engine" | "bib_mode" | "extra_args" | "job_name" | "timeout_s" | "memory_mb";

/** The form as typed: numbers and arguments stay text until Save. */
interface Form {
  name: string;
  engine: ProfileOut["engine"];
  bib_mode: ProfileOut["bib_mode"];
  extra_args: string;
  job_name: string;
  timeout_s: string;
  memory_mb: string;
}

const ENGINE_CHOICES = [{ value: "auto", label: "Automatic" }, ...ENGINES.map((e) => ({ value: e.id, label: e.label }))];
const BIB_CHOICES = [
  { value: "auto", label: "Automatic" },
  { value: "bibtex", label: "BibTeX" },
  { value: "biber", label: "Biber" },
  { value: "none", label: "None" },
];
const NEW_NAME = "New profile";

function toForm(p: ProfileOut | null): Form {
  return {
    name: p?.name ?? "",
    engine: p?.engine ?? "auto",
    bib_mode: p?.bib_mode ?? "auto",
    extra_args: p?.extra_args.join(" ") ?? "",
    job_name: p?.job_name ?? "",
    timeout_s: p?.timeout_s?.toString() ?? "",
    memory_mb: p?.memory_mb?.toString() ?? "",
  };
}

/** Blank inherits (null); anything else goes as a number, and the backend says if it is out of range. */
const numberOf = (text: string) => (text.trim() === "" ? null : Number(text));

function toBody(f: Form) {
  return {
    name: f.name,
    engine: f.engine,
    bib_mode: f.bib_mode,
    extra_args: f.extra_args.split(/\s+/).filter(Boolean),
    job_name: f.job_name.trim() || null,
    timeout_s: numberOf(f.timeout_s),
    memory_mb: numberOf(f.memory_mb),
  };
}

/** A name no profile of the main file has: "New profile", then "New profile 2"… */
function freshName(profiles: ProfileOut[]): string {
  const taken = new Set(profiles.map((p) => p.name.toLowerCase()));
  let name = NEW_NAME;
  for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${NEW_NAME} ${n}`;
  return name;
}

/** Spec 3.1: the selected main file's build profiles: New, Duplicate, Rename, Delete, the form, Remove from main files. */
export function ProfilesDialog({ projectId, rootId, onClose }: ProfilesDialogProps) {
  const main = useProjects((s) => s.projects.find((p) => p.id === projectId)?.main_files.find((m) => m.id === rootId));
  const [shownId, setShownId] = useState<string | null>(main?.profile_id ?? main?.profiles[0]?.id ?? null);
  const shown = main?.profiles.find((p) => p.id === shownId) ?? main?.profiles[0] ?? null;
  const [form, setForm] = useState<Form>(() => toForm(shown));
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  /** What waits for "Discard changes to …?" to be answered. */
  const [pending, setPending] = useState<(() => void) | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const uid = useId();

  // Another profile shown (picked, created, or the shown one deleted): its saved values replace the form.
  useEffect(() => {
    setForm(toForm(shown));
    setErrors({});
  }, [shown?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // The main file was removed (here or in another window).
  useEffect(() => {
    if (!main) onClose();
  }, [main, onClose]);

  if (!main) return null;
  const profiles = main.profiles;

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await work();
    } catch (e) {
      const field = e instanceof ApiError && e.code === "invalid_setting" ? (e.detail as { field?: string } | null)?.field : undefined;
      if (field && field in form) setErrors({ [field as FieldName]: e instanceof Error ? e.message : "" });
      else setProblem(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }
  const refresh = () => useProjects.getState().refresh(projectId);

  const create = () =>
    run(async () => {
      const p = await api.post<ProfileOut>(`/roots/${rootId}/profiles`, { name: freshName(profiles) });
      await refresh();
      setShownId(p.id);
    });
  const duplicate = () =>
    run(async () => {
      if (!shown) return;
      const p = await api.post<ProfileOut>(`/profiles/${shown.id}/duplicate`);
      await refresh();
      setShownId(p.id);
    });
  const remove = () =>
    run(async () => {
      if (!shown) return;
      await api.del(`/profiles/${shown.id}`);
      setShownId(null);
      await refresh();
    });
  const save = () =>
    run(async () => {
      if (!shown) return;
      setErrors({});
      await api.patch<ProfileOut>(`/profiles/${shown.id}`, toBody(form));
      await refresh();
    });
  const removeMain = () =>
    run(async () => {
      await api.del(`/projects/${projectId}/roots/${rootId}`);
      await refresh().catch(() => {});
      onClose();
    });

  /** Switching, New, Duplicate and Delete replace the form: unsaved edits are asked about first. */
  const dirty = shown !== null && JSON.stringify(toBody(form)) !== JSON.stringify(toBody(toForm(shown)));
  const guard = (then: () => void) => () => (dirty ? setPending(() => then) : then());

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  /** A labelled control with its help and the server's message for it, both read as its description. */
  function field(name: FieldName, label: string, help: ReactNode, control: (props: FieldProps) => ReactNode) {
    const id = `${uid}-${name}`;
    const helpId = `${id}-help`;
    const errorId = `${id}-error`;
    const error = errors[name];
    return (
      <div className={styles.field}>
        <label className={styles.label} htmlFor={id}>
          {label}
        </label>
        {control({
          id,
          "aria-invalid": error ? true : undefined,
          "aria-describedby": [help ? helpId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined,
        })}
        {help && (
          <p id={helpId} className={styles.help}>
            {help}
          </p>
        )}
        {error && (
          <p id={errorId} className={styles.error}>
            {error}
          </p>
        )}
      </div>
    );
  }

  const footer = pending ? (
    <>
      <span className={styles.confirm}>Discard changes to {shown?.name}?</span>
      <Button onClick={() => setPending(null)}>Keep editing</Button>
      <Button
        variant="danger"
        onClick={() => {
          setPending(null);
          pending();
        }}
      >
        Discard
      </Button>
    </>
  ) : confirmRemove ? (
    <>
      <span className={styles.confirm}>
        {main.rel_path} stays in the folder; its {profiles.length === 1 ? "profile goes" : `${profiles.length} profiles go`}.
      </span>
      <Button onClick={() => setConfirmRemove(false)}>Cancel</Button>
      <Button variant="danger" disabled={busy} onClick={removeMain}>
        Remove {main.rel_path}
      </Button>
    </>
  ) : (
    <>
      <Button variant="ghost" className={styles.removeMain} onClick={() => setConfirmRemove(true)}>
        Remove from main files
      </Button>
      <Button onClick={onClose}>Close</Button>
      <Button variant="primary" disabled={busy || !shown} onClick={save}>
        Save
      </Button>
    </>
  );

  return (
    <Dialog title={`Profiles of ${main.rel_path}`} open onClose={onClose} footer={footer} wide>
      <div className={styles.layout}>
        <div className={styles.side}>
          <ul className={styles.list} aria-label="Profiles">
            {profiles.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  className={styles.profile}
                  aria-current={p.id === shown?.id ? "true" : undefined}
                  onClick={p.id === shown?.id ? undefined : guard(() => setShownId(p.id))}
                >
                  {p.name}
                </button>
              </li>
            ))}
          </ul>
          <div className={styles.actions}>
            <Button size="sm" disabled={busy} onClick={guard(create)}>
              New
            </Button>
            <Button size="sm" disabled={busy || !shown} onClick={guard(duplicate)}>
              Duplicate
            </Button>
            <Button
              size="sm"
              disabled={!shown}
              onClick={() => {
                nameRef.current?.focus();
                nameRef.current?.select();
              }}
            >
              Rename
            </Button>
            <Button
              size="sm"
              variant="danger"
              disabled={busy || profiles.length < 2}
              title={profiles.length < 2 ? "A main file keeps at least one profile." : undefined}
              onClick={guard(remove)}
            >
              Delete
            </Button>
          </div>
        </div>
        <div className={styles.form}>
          {problem && (
            <p className={styles.error} role="alert">
              {problem}
            </p>
          )}
          {field("name", "Name", null, (props) => (
            <input
              {...props}
              ref={nameRef}
              className={styles.input}
              maxLength={40}
              value={form.name}
              onChange={(e) => set("name", e.target.value)}
            />
          ))}
          {field(
            "engine",
            "Engine",
            <>
              Automatic uses the main file's <code>% !TEX program</code> line, otherwise the project's engine for Automatic
              profiles{shown?.engine === "auto" ? ` (now ${ENGINES.find((e) => e.id === shown.resolved_engine)?.label ?? shown.resolved_engine})` : ""}.
            </>,
            (props) => (
              <select {...props} className={styles.select} value={form.engine} onChange={(e) => set("engine", e.target.value as Form["engine"])}>
                {ENGINE_CHOICES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            ),
          )}
          {field(
            "bib_mode",
            "Bibliography",
            "latexmk picks BibTeX or Biber from the document; both choices make it always run.",
            (props) => (
              <select {...props} className={styles.select} value={form.bib_mode} onChange={(e) => set("bib_mode", e.target.value as Form["bib_mode"])}>
                {BIB_CHOICES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            ),
          )}
          {field(
            "extra_args",
            "Extra arguments",
            "Passed to the engine, separated by spaces, for example -halt-on-error.",
            (props) => (
              <input
                {...props}
                className={`${styles.input} ${styles.mono}`}
                spellCheck={false}
                autoComplete="off"
                value={form.extra_args}
                onChange={(e) => set("extra_args", e.target.value)}
              />
            ),
          )}
          {field("job_name", "Job name", "Names the PDF and log. Blank uses the main file's name.", (props) => (
            <input
              {...props}
              className={`${styles.input} ${styles.mono}`}
              spellCheck={false}
              autoComplete="off"
              maxLength={64}
              value={form.job_name}
              onChange={(e) => set("job_name", e.target.value)}
            />
          ))}
          <div className={styles.pair}>
            {field("timeout_s", "Time limit (s)", "Blank uses the Compile settings.", (props) => (
              <input
                {...props}
                type="number"
                min={10}
                max={3600}
                className={styles.input}
                placeholder="Inherited"
                value={form.timeout_s}
                onChange={(e) => set("timeout_s", e.target.value)}
              />
            ))}
            {field("memory_mb", "Memory limit (MB)", "Blank uses the Compile settings.", (props) => (
              <input
                {...props}
                type="number"
                min={1024}
                max={65536}
                className={styles.input}
                placeholder="Inherited"
                value={form.memory_mb}
                onChange={(e) => set("memory_mb", e.target.value)}
              />
            ))}
          </div>
        </div>
      </div>
    </Dialog>
  );
}

interface FieldProps {
  id: string;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
}
