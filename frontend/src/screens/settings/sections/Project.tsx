import { TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { api } from "../../../api/client";
import type { RootCandidate } from "../../../api/types";
import { Button } from "../../../components/Button";
import { useProjects } from "../../../stores/projects";
import { TRUST_CHOICES } from "../../editor/TrustDialog";
import { messageOf, Row, settingItem, type Section } from "../SettingRow";
import { engineLabel, engineSelect } from "./Compile";
import styles from "../Settings.module.css";

const useProject = () => useProjects((s) => s.projects.find((p) => p.id === s.current));

function MainFile() {
  const project = useProject();
  const [roots, setRoots] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const id = project?.id;
  useEffect(() => {
    if (!id) return;
    let live = true;
    api
      .get<RootCandidate[]>(`/projects/${id}/analysis/roots`)
      .then((r) => live && setRoots(r.map((c) => c.rel_path)))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [id]);
  if (!project) return null;
  const current = project.default_root ?? "";
  const choices = current && !roots.includes(current) ? [current, ...roots] : roots;
  return (
    <Row label="Main file" help="Compile builds this file. A % !TEX root line at the top of a file is used as the default." error={error}>
      {({ id: fieldId }) => (
        <select
          id={fieldId}
          className={`${styles.select} ${styles.mono}`}
          value={current}
          onChange={(e) => {
            setError(null);
            useProjects
              .getState()
              .patchProject(project.id, { default_root: e.target.value })
              .catch((err) => setError(messageOf(err)));
          }}
        >
          {!current && <option value="">None</option>}
          {choices.map((path) => (
            <option key={path} value={path}>
              {path}
            </option>
          ))}
        </select>
      )}
    </Row>
  );
}

/** The choice is applied only with Apply, as in the trust dialog: arrow keys move through a radio group and wrap. */
function Trust() {
  const project = useProject();
  const saved = project?.trust;
  const [choice, setChoice] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const name = useId();
  useEffect(() => setChoice(saved), [saved]);
  if (!project) return null;

  async function apply() {
    if (!project || !choice) return;
    setBusy(true);
    setError(null);
    try {
      await useProjects.getState().patchProject(project.id, { trust: choice });
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Row plain label="Trust" error={error}>
      {({ labelId }) => (
        <>
          <div role="radiogroup" aria-labelledby={labelId} className={styles.trust}>
            {TRUST_CHOICES.map((c) => (
              <div key={c.value} className={styles.choice}>
                <label className={styles.choiceTitle}>
                  <input
                    type="radio"
                    name={name}
                    value={c.value}
                    checked={choice === c.value}
                    aria-describedby={`${name}-${c.value}`}
                    onChange={() => setChoice(c.value)}
                  />
                  {c.title}
                </label>
                <p id={`${name}-${c.value}`} className={c.value === "trusted_shell" ? styles.warn : styles.help}>
                  {c.value === "trusted_shell" && <TriangleAlert size={14} aria-hidden="true" />}
                  {c.text}
                </p>
              </div>
            ))}
          </div>
          <Button size="sm" disabled={busy || choice === saved} onClick={() => void apply()}>
            Apply
          </Button>
        </>
      )}
    </Row>
  );
}

export const projectSection: Section = {
  id: "project",
  title: "This project",
  items: [
    { label: "Main file", terms: "% !TEX root", scope: "project", render: () => <MainFile /> },
    settingItem({
      setting: "compile.default_engine",
      label: "Engine for Automatic profiles",
      help: "A % !TEX program line at the top of the main file is used as the default.",
      format: engineLabel,
      control: engineSelect,
      scope: "project",
    }),
    { label: "Trust", terms: "Restricted Trusted shell escape latexmkrc", scope: "project", render: () => <Trust /> },
  ],
};
