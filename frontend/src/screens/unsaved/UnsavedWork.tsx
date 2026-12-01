import { ArrowLeft } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../../api/client";
import type { DraftCheck, DraftSummary, ProjectOut } from "../../api/types";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { useProjects } from "../../stores/projects";
import { BannerSlot } from "../BannerSlot";
import { formatWhen } from "../projects/format";
import { LocateDialog, pickFolder } from "../projects/LocateDialog";
import styles from "./UnsavedWork.module.css";

/** Spec 9: what will happen to a draft, in the spec's words. */
const STATUS = {
  restore: "Restores when you open the project",
  changed: "File changed since; you'll choose which to keep",
  missing: "Kept until the folder is found",
  removed: "Its project was removed from the list",
  unchecked: "Couldn't check this draft. Try again.",
};

type Kind = keyof typeof STATUS;

interface Row {
  draft: DraftSummary;
  kind: Kind;
}

interface Group {
  id: string;
  name: string;
  path: string;
  known: boolean;
  missing: boolean;
  rows: Row[];
}

function kindOf(action: DraftCheck["action"]): Kind {
  if (action === "folder_missing") return "missing";
  return action === "conflict" || action === "file_deleted" ? "changed" : "restore";
}

function messageOf(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.";
}

/** Every draft of every project; a known project's drafts go through the same check the restore uses. */
async function loadGroups(): Promise<Group[]> {
  const all = await api.get<DraftSummary[]>("/drafts");
  const byProject = new Map<string, DraftSummary[]>();
  for (const d of all) byProject.set(d.project_id, [...(byProject.get(d.project_id) ?? []), d]);
  return Promise.all(
    [...byProject].map(async ([id, drafts]): Promise<Group> => {
      const first = drafts[0];
      const base = { id, name: first.project_name, path: first.project_path, known: first.known };
      if (!first.known) {
        return { ...base, missing: false, rows: drafts.map((draft) => ({ draft, kind: "removed" })) };
      }
      // A draft equal to its file is cleared by the check itself ("drop"): it is no longer unsaved work, so no row.
      // A failed check says so: what would happen to the draft isn't known (its folder may be gone).
      const checks = await api.post<DraftCheck[]>(`/projects/${id}/drafts/check`).catch(() => null);
      const rows = drafts.flatMap((draft): Row[] => {
        const c = checks?.find((x) => x.path === draft.path);
        if (checks && (!c || c.action === "drop")) return [];
        return [{ draft, kind: c ? kindOf(c.action) : "unchecked" }];
      });
      return { ...base, missing: rows.some((r) => r.kind === "missing"), rows };
    }),
  ).then((groups) => groups.filter((g) => g.rows.length > 0));
}

export function UnsavedWork({ onBack }: { onBack: () => void }) {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [discarding, setDiscarding] = useState<{ group: Group; row: Row } | null>(null);
  const [locating, setLocating] = useState<{ group: Group; path: string } | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const cancel = useRef<HTMLButtonElement>(null);

  const reload = useCallback(async () => {
    let counts: Record<string, number> | null = null;
    try {
      const loaded = await loadGroups();
      setGroups(loaded);
      counts = Object.fromEntries(loaded.map((g) => [g.id, g.rows.length]));
    } catch (e) {
      setError(`Could not load the unsaved work. ${messageOf(e)}`);
      setGroups((g) => g ?? []);
    }
    // The project list's count follows the rows shown here.
    void useProjects
      .getState()
      .load()
      .catch(() => {})
      .then(() => counts && useProjects.setState({ drafts: counts }));
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  // Entering the screen: its heading has the focus (WCAG 2.4.3).
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !document.querySelector('[aria-modal="true"]')) onBack();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onBack]);

  function attempt(work: Promise<unknown>) {
    setError(null);
    work.catch((e) => setError(messageOf(e)));
  }

  async function copy(g: Group, r: Row) {
    // Read when asked, so the text is the draft as it is now, for a project with its folder, without it, or removed.
    const stored = await api.get<{ path: string; content: string }[]>(`/drafts/${g.id}`);
    const draft = stored.find((x) => x.path === r.draft.path);
    if (!draft) throw new Error("This draft no longer exists.");
    await navigator.clipboard.writeText(draft.content);
    setCopied(`${g.id}/${r.draft.path}`);
  }

  async function discard() {
    if (!discarding) return;
    const { group, row } = discarding;
    setDiscarding(null);
    try {
      await api.del(`/drafts/${group.id}?path=${encodeURIComponent(row.draft.path)}`);
    } catch (e) {
      setError(`Nothing was discarded. ${messageOf(e)}`);
    }
    await reload();
  }

  async function locate(g: Group) {
    const path = await pickFolder({ name: g.name });
    if (path) setLocating({ group: g, path });
  }

  function relink(same: boolean) {
    if (!locating) return;
    const { group, path } = locating;
    setLocating(null);
    // The project opens in this window with its drafts checked, so the screen has nothing more to show for it.
    attempt(
      useProjects
        .getState()
        .relink(group.id, path, same)
        .finally(() => void reload()),
    );
  }

  /** Registers the recorded folder again, then enters it like Locate…, so its drafts go through the restore check. */
  async function adopt(g: Group) {
    try {
      const p = await api.post<ProjectOut>("/projects/open", { path: g.path });
      useProjects.setState((s) => ({ projects: [...s.projects.filter((x) => x.id !== p.id), p] }));
      await useProjects.getState().openInWindow(p.id, false);
    } finally {
      void reload();
    }
  }

  const total = groups?.reduce((n, g) => n + g.rows.length, 0) ?? 0;

  return (
    <main className={styles.screen}>
      <header className={styles.header}>
        <Button onClick={onBack} title="Back (Esc)">
          <ArrowLeft size={14} aria-hidden="true" />
          Back
        </Button>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          Unsaved work{groups ? ` (${total})` : ""}
        </h1>
      </header>
      <BannerSlot />

      {error && (
        <Banner kind="error" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      )}

      <div className={styles.content}>
        {groups?.length === 0 ? (
          <p className={styles.empty}>Nothing unsaved. Drafts of edits you haven't saved show here until you save or discard them.</p>
        ) : (
          groups?.map((g) => (
            <section key={g.id} className={styles.group} aria-labelledby={`unsaved-${g.id}`}>
              <h2 id={`unsaved-${g.id}`} className={styles.groupName}>
                {g.name}
              </h2>
              {g.path && <p className={styles.groupPath}>{g.path}</p>}
              <ul className={styles.list}>
                {g.rows.map((r) => (
                  <li key={r.draft.path} className={styles.item}>
                    <div className={styles.what}>
                      <span className={styles.file}>{r.draft.path}</span>
                      <span className={styles.status}>{STATUS[r.kind]}</span>
                      <span className={styles.status} role="status">
                        {copied === `${g.id}/${r.draft.path}` ? "Copied to the clipboard" : ""}
                      </span>
                    </div>
                    <span className={styles.when}>{formatWhen(r.draft.saved_at)}</span>
                    <div className={styles.actions}>
                      {r.kind === "unchecked" && (
                        <Button size="sm" onClick={() => void reload()}>
                          Retry
                        </Button>
                      )}
                      {g.known && !g.missing && r.kind !== "unchecked" && (
                        <Button size="sm" onClick={() => attempt(useProjects.getState().openInWindow(g.id, false))}>
                          Open project
                        </Button>
                      )}
                      {g.known && g.missing && (
                        <Button size="sm" onClick={() => attempt(locate(g))}>
                          Locate folder…
                        </Button>
                      )}
                      {!g.known && g.path && (
                        <Button size="sm" onClick={() => attempt(adopt(g))}>
                          Open this folder
                        </Button>
                      )}
                      <Button size="sm" onClick={() => attempt(copy(g, r))}>
                        Copy text
                      </Button>
                      <Button size="sm" variant="danger" onClick={() => setDiscarding({ group: g, row: r })}>
                        Discard…
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))
        )}
      </div>

      <Dialog
        title="Discard draft"
        open={discarding !== null}
        onClose={() => setDiscarding(null)}
        initialFocus={cancel}
        footer={
          <>
            <Button ref={cancel} onClick={() => setDiscarding(null)}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void discard()}>
              Discard draft
            </Button>
          </>
        }
      >
        <p>
          Discard the unsaved draft of <strong>{discarding?.row.draft.path}</strong> in {discarding?.group.name}? The draft is
          deleted and can't be brought back. The file on disk is not changed, and other drafts stay.
        </p>
      </Dialog>

      <LocateDialog located={locating ? locating.path : null} onCancel={() => setLocating(null)} onChoose={relink} />
    </main>
  );
}
