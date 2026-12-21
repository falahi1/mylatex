import { Check, ChevronDown } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../../api/client";
import type { ProfileOut, ProjectOut, RootCandidate } from "../../api/types";
import { Menu, type MenuItem } from "../../components/Menu";
import { selectionOf, useProjects } from "../../stores/projects";
import { Picker } from "./Picker";
import { ProfilesDialog } from "./ProfilesDialog";
import { engineLabelOf } from "./useEngine";
import styles from "./TopBar.module.css";

interface MainFileMenuProps {
  project: ProjectOut;
  /** Project-relative paths of every file in the tree, for Add main file…. */
  files: string[];
  /** Runs a change; the top bar shows why it failed. */
  onAttempt: (work: Promise<unknown>) => void;
}

/** Spec 3.1: at most this many detected documents under Other documents found. */
const FOUND_LIMIT = 8;

const BIB: Record<ProfileOut["bib_mode"], string | null> = { auto: null, always: "Bibliography always", none: "No bibliography" };

/** "XeLaTeX · Bibliography always", "pdfLaTeX · job handout". */
export function profileSummary(p: ProfileOut): string {
  return [engineLabelOf(p.resolved_engine), BIB[p.bib_mode], p.job_name && `job ${p.job_name}`].filter(Boolean).join(" · ");
}

/** The top bar's Main file › Profile control (spec 3.1): one click picks a main file and a profile. */
export function MainFileMenu({ project, files, onAttempt }: MainFileMenuProps) {
  const [found, setFound] = useState<string[]>([]);
  const [dialog, setDialog] = useState<"add" | "profiles" | null>(null);
  const { mainFile, profile } = selectionOf(project);
  const mains = project.main_files;
  const isMain = useMemo(() => new Set(mains.map((m) => m.rel_path)), [mains]);
  const patch = useProjects.getState().patchProject;

  // The detected documents are read when the menu opens, so they follow the files.
  function readFound() {
    api
      .get<RootCandidate[]>(`/projects/${project.id}/analysis/roots`)
      .then((r) => setFound(r.map((c) => c.rel_path)))
      .catch(() => {});
  }

  // Adding a main file selects it with its last (for a new one, its Default) profile.
  const addAndSelect = (rel: string) => onAttempt(patch(project.id, { default_root: rel }));
  const select = (profileId: string) => onAttempt(patch(project.id, { selected_profile_id: profileId }));

  const items: MenuItem[] = [];
  for (const m of mains) {
    if (m.missing) {
      items.push({ label: m.rel_path, hint: "missing", onSelect: () => {} });
      items.push({
        label: `Remove ${m.rel_path}`,
        indent: true,
        onSelect: () =>
          onAttempt(
            api.del(`/projects/${project.id}/roots/${m.id}`).then(() => useProjects.getState().refresh(project.id)),
          ),
      });
      continue;
    }
    const last = m.profile_id ?? m.profiles[0]?.id;
    items.push({ label: m.rel_path, onSelect: () => last && select(last) });
    for (const p of m.profiles) {
      items.push({
        label: p.name,
        hint: profileSummary(p),
        indent: true,
        icon: p.id === profile?.id ? Check : undefined,
        onSelect: () => select(p.id),
      });
    }
  }
  if (mains.length === 0) items.push({ heading: "No main file yet" });
  const others = found.filter((f) => !isMain.has(f)).slice(0, FOUND_LIMIT);
  if (others.length) {
    items.push("separator", { heading: "Other documents found" });
    for (const f of others) items.push({ label: f, indent: true, onSelect: () => addAndSelect(f) });
  }
  items.push("separator");
  if (mainFile) items.push({ label: "Edit profiles…", onSelect: () => setDialog("profiles") });
  items.push({ label: "Add main file…", onSelect: () => setDialog("add") });

  const texFiles = files.filter((f) => f.toLowerCase().endsWith(".tex") && !isMain.has(f)).map((f) => ({ id: f, label: f }));
  const label = mainFile ? `${mainFile.rel_path} › ${profile?.name ?? ""}` : "none";

  return (
    <>
      <Menu
        label={`Main file and profile: ${label}`}
        align="start"
        items={items}
        onOpen={readFound}
        triggerTitle={mainFile ? `Main file: ${mainFile.rel_path} · Profile: ${profile?.name ?? ""}` : "No main file"}
        triggerClassName={styles.mainFile}
        triggerContent={
          <>
            {mainFile ? (
              <>
                <span data-main-part="" className={styles.mainPart}>
                  <span className={`${styles.truncate} ${styles.mono}`}>{mainFile.rel_path}</span>
                  <span className={styles.meta} aria-hidden="true">
                    ›
                  </span>
                </span>
                <span className={styles.truncate}>{profile?.name}</span>
              </>
            ) : (
              <span className={styles.meta}>No main file</span>
            )}
            <ChevronDown size={14} aria-hidden="true" />
          </>
        }
      />
      {dialog === "add" && (
        <Picker
          title="Add main file"
          placeholder="File name, for example thesis.tex…"
          emptyText="No other .tex file."
          items={texFiles}
          onPick={addAndSelect}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "profiles" && mainFile && (
        <ProfilesDialog projectId={project.id} rootId={mainFile.id} onClose={() => setDialog(null)} />
      )}
    </>
  );
}
