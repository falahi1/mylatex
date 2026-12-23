import { useId, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { errorText, joinPath } from "./errors";
import styles from "./ProjectDialogs.module.css";

type Start = "blank" | "article" | "copy";

interface Props {
  onClose: () => void;
  onCreated: (project: ProjectOut) => void;
}

export function nameProblem(e: ApiError, name: string, where: string): string {
  if (e.code === "target_exists") return `A folder named "${name}" already exists in ${where}. Choose another name.`;
  return "That name can't be used for a folder. Avoid \\ / : * ? \" < > | and a name that ends in a dot or space.";
}

export function NewProjectDialog({ onClose, onCreated }: Props) {
  const uid = useId();
  const defaultDir = useSettings((s) => s.values["general.default_project_dir"]?.value) as string | undefined;
  const projects = useProjects((s) => s.projects);
  const sources = projects.filter((p) => !p.missing);

  const [name, setName] = useState("");
  const [location, setLocation] = useState(defaultDir ?? "");
  const [start, setStart] = useState<Start>("article");
  const [sourceId, setSourceId] = useState(sources[0]?.id ?? "");
  const [nameError, setNameError] = useState<string | null>(null);
  const [otherError, setOtherError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  // A duplicate whose rename failed is kept, so a retry renames it instead of copying again.
  const [copy, setCopy] = useState<ProjectOut | null>(null);

  const nameInput = useRef<HTMLInputElement>(null);
  const trimmed = name.trim();
  const isCopy = start === "copy";
  const source = sources.find((p) => p.id === sourceId);
  const where = isCopy ? (source?.path.replace(/[\\/][^\\/]*$/, "") ?? "") : location;
  const canCreate = trimmed !== "" && !busy && (isCopy ? source !== undefined : location !== "");

  async function change() {
    setPicking(true);
    setOtherError(null);
    try {
      const r = await api.post<{ path: string | null }>("/dialog/folder", {
        initial: location || null,
        title: "Choose a folder for the project",
      });
      if (r.path) setLocation(r.path.replace(/\//g, "\\"));
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "dialog_busy")) setOtherError(errorText(e));
    } finally {
      setPicking(false);
    }
  }

  /** Closing while Change… is waiting closes the Windows dialog too, so it isn't left on screen. */
  function close() {
    if (picking) api.post("/dialog/folder/cancel").catch(() => {});
    onClose();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!canCreate) return;
    setBusy(true);
    setNameError(null);
    setOtherError(null);
    try {
      if (isCopy) {
        const made = copy ?? (await api.post<ProjectOut>(`/projects/${sourceId}/duplicate`));
        setCopy(made);
        const renamed = await api.post<ProjectOut>(`/projects/${made.id}/rename`, { name: trimmed });
        onCreated(renamed);
      } else {
        const made = await api.post<ProjectOut>("/projects", { parent_path: location, name: trimmed, skeleton: start });
        onCreated(made);
      }
    } catch (err) {
      if (err instanceof ApiError && (err.code === "target_exists" || err.code === "path_outside_project")) {
        setNameError(nameProblem(err, trimmed, where));
        nameInput.current?.focus();
      } else {
        setOtherError(errorText(err));
      }
    } finally {
      setBusy(false);
    }
  }

  const formId = `${uid}-form`;
  const nameId = `${uid}-name`;
  const errId = `${uid}-name-error`;

  return (
    <Dialog
      title="New project"
      open
      onClose={close}
      footer={
        <>
          <Button onClick={close}>Cancel</Button>
          <Button variant="primary" type="submit" form={formId} disabled={!canCreate}>
            Create project
          </Button>
        </>
      }
    >
      <form id={formId} className={styles.form} onSubmit={submit}>
        <div className={styles.field}>
          <label className={styles.label} htmlFor={nameId}>
            Name
          </label>
          <input
            id={nameId}
            ref={nameInput}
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

        <div className={styles.field}>
          <label className={styles.label} htmlFor={`${uid}-loc`}>
            Location
          </label>
          <div className={styles.row}>
            <input
              id={`${uid}-loc`}
              name="project_location"
              className={styles.input}
              value={isCopy ? "" : location}
              placeholder={isCopy ? "beside the original" : undefined}
              onChange={(e) => setLocation(e.target.value)}
              disabled={isCopy}
              autoComplete="off"
              spellCheck={false}
            />
            <Button onClick={change} disabled={isCopy || picking}>
              Change…
            </Button>
          </div>
          {!isCopy && trimmed !== "" && location !== "" && (
            <p className={styles.preview}>
              Creates <code>{joinPath(location, trimmed)}</code>
            </p>
          )}
        </div>

        <fieldset className={styles.choices}>
          <legend>Start with</legend>
          <label className={styles.choice}>
            <input type="radio" name={`${uid}-start`} checked={start === "blank"} onChange={() => setStart("blank")} />
            <span className={styles.choiceText}>
              <span className={styles.choiceName}>Blank</span>
              <span className={styles.hint}>An empty folder.</span>
            </span>
          </label>
          <label className={styles.choice}>
            <input type="radio" name={`${uid}-start`} checked={start === "article"} onChange={() => setStart("article")} />
            <span className={styles.choiceText}>
              <span className={styles.choiceName}>Article</span>
              <span className={styles.hint}>main.tex already linked to references.bib, and an empty figures folder.</span>
            </span>
          </label>
          <label className={styles.choice}>
            <input type="radio" name={`${uid}-start`} checked={start === "copy"} onChange={() => setStart("copy")} />
            <span className={styles.choiceText}>
              <span className={styles.choiceName}>Copy of a project…</span>
              <span className={styles.hint}>Use one of your projects as a template. Created beside the original.</span>
            </span>
          </label>
        </fieldset>

        {isCopy &&
          (sources.length > 0 ? (
            <div className={styles.field}>
              <label className={styles.label} htmlFor={`${uid}-src`}>
                Copy of
              </label>
              <select
                id={`${uid}-src`}
                className={styles.select}
                value={sourceId}
                onChange={(e) => {
                  setSourceId(e.target.value);
                  setCopy(null);
                }}
              >
                {sources.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <p className={styles.note}>You have no projects to copy yet.</p>
          ))}

        {otherError && (
          <p className={styles.error} role="alert">
            {otherError}
          </p>
        )}
      </form>
    </Dialog>
  );
}
