import { FileArchive, FileClock, FolderOpen, Plus, RefreshCw, Search, Settings } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ApiError } from "../../api/client";
import type { ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Banner } from "../../components/Banner";
import { ThemeToggle } from "../../components/ThemeToggle";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { LocateDialog, pickFolder } from "./LocateDialog";
import { DeleteDialog, RemoveDialog, RenameDialog } from "./ManageDialogs";
import { missingTool, texSummary, toolLabel } from "./format";
import { BannerSlot } from "../BannerSlot";
import { NARROW_PX } from "../narrow";
import { ProjectRow } from "./ProjectRow";
import styles from "./ProjectList.module.css";

interface ProjectListProps {
  onNewProject: () => void;
  onOpenFolder: () => void;
  /** A ZIP was chosen to import. */
  onImportZip: (file: File) => void;
  /** Opens the Unsaved work screen; the header button shows only when there are drafts. */
  onUnsavedWork?: () => void;
  /** Opens the Settings screen (the header's last button, spec 7). */
  onSettings?: () => void;
}

const byOpened = (a: ProjectOut, b: ProjectOut) => b.last_opened_at.localeCompare(a.last_opened_at);

function messageOf(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.";
}

export function ProjectList({ onNewProject, onOpenFolder, onImportZip, onUnsavedWork, onSettings }: ProjectListProps) {
  const s = useProjects();
  const defaultDir = useSettings((st) => st.values["general.default_project_dir"]?.value);
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** What a screen reader hears after an action that moves things (Duplicate). */
  const [announcement, setAnnouncement] = useState("");
  /** The row to focus once it has rendered. */
  const [focusId, setFocusId] = useState<string | null>(null);
  const [locating, setLocating] = useState<{ project: ProjectOut; path: string } | null>(null);
  const [managing, setManaging] = useState<{ kind: "rename" | "remove" | "delete"; project: ProjectOut } | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const body = useRef<HTMLTableElement>(null);
  const root = useRef<HTMLElement>(null);
  const zipInput = useRef<HTMLInputElement>(null);
  const [narrow, setNarrow] = useState(false);

  // The editor's narrow rule, on this screen's own width: Open folder…, Import ZIP… and New project then show only their icons.
  useLayoutEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0;
      if (w > 0) setNarrow(w <= NARROW_PX);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const { load, loadTex } = useProjects.getState();
    load().catch((e) => setError(`Could not load the project list. ${messageOf(e)}`));
    loadTex().catch(() => {});
  }, []);

  const { pinned, recent } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const shown = s.projects.filter((p) => !q || p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q));
    return {
      pinned: shown.filter((p) => p.pinned).sort(byOpened),
      recent: shown.filter((p) => !p.pinned).sort(byOpened),
    };
  }, [s.projects, query]);
  const ordered = useMemo(() => [...pinned, ...recent], [pinned, recent]);
  const tabbableId = ordered.find((p) => p.id === selectedId)?.id ?? ordered[0]?.id;

  useEffect(() => {
    function onKey(e: globalThis.KeyboardEvent) {
      if (!e.ctrlKey || e.altKey || e.shiftKey || document.querySelector('[aria-modal="true"]')) return;
      const key = e.key.toLowerCase();
      if (key === "n") onNewProject();
      else if (key === "o") onOpenFolder();
      else if (key === "f") {
        search.current?.focus();
        search.current?.select();
      } else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onNewProject, onOpenFolder]);

  // The copy's row exists only after the list reloads; focus it then, with the query moveSelection uses.
  useEffect(() => {
    const el = focusId && body.current?.querySelector<HTMLElement>(`tr[data-id="${focusId}"]`);
    if (!el) return;
    el.focus();
    setFocusId(null);
  }, [focusId, ordered]);

  function attempt(work: Promise<unknown>) {
    setError(null);
    work.catch((e) => setError(messageOf(e)));
  }

  function moveSelection(from: string | null, delta: 1 | -1) {
    const i = ordered.findIndex((p) => p.id === from);
    const next = ordered[Math.min(ordered.length - 1, Math.max(0, i + delta))];
    if (!next) return;
    setSelectedId(next.id);
    body.current?.querySelector<HTMLElement>(`tr[data-id="${next.id}"]`)?.focus();
  }

  async function locate(p: ProjectOut) {
    const path = await pickFolder(p);
    if (path) setLocating({ project: p, path });
  }

  async function duplicate(p: ProjectOut) {
    const made = await s.duplicate(p.id);
    setSelectedId(made.id);
    setAnnouncement(`Duplicated as ${made.name}`);
    setFocusId(made.id);
  }

  function relink(same: boolean) {
    if (!locating) return;
    const { project, path } = locating;
    setLocating(null);
    attempt(s.relink(project.id, path, same));
  }

  function onSearchKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      moveSelection(null, 1);
    }
  }

  function renderRow(p: ProjectOut) {
    return (
      <ProjectRow
        key={p.id}
        project={p}
        selected={p.id === selectedId}
        tabbable={p.id === tabbableId}
        drafts={s.drafts[p.id] ?? 0}
        build={s.lastBuild[p.id]}
        onSelect={() => setSelectedId(p.id)}
        onArrow={(d) => moveSelection(p.id, d)}
        onOpen={(newWindow) => attempt(s.openInWindow(p.id, newWindow))}
        onPin={(on) => attempt(s.pin(p.id, on))}
        onLocate={() => attempt(locate(p))}
        onReveal={() => attempt(s.reveal(p.id))}
        onRevealOutput={() => attempt(s.revealOutput(p.id))}
        onRename={() => setManaging({ kind: "rename", project: p })}
        onDuplicate={() => attempt(duplicate(p))}
        onRemove={() => setManaging({ kind: "remove", project: p })}
        onDelete={() => setManaging({ kind: "delete", project: p })}
      />
    );
  }

  const unsaved = Object.values(s.drafts).reduce((n, c) => n + c, 0);
  const empty = s.loaded && s.projects.length === 0;
  const noMatch = s.loaded && !empty && ordered.length === 0;
  const missing = s.tex ? missingTool(s.tex) : null;

  return (
    <main ref={root} className={styles.screen}>
      <header className={styles.header}>
        <h1 className={styles.appName} tabIndex={-1}>
          MyLaTeX
        </h1>
        <div className={styles.search}>
          <Search size={14} aria-hidden="true" />
          <input
            ref={search}
            type="search"
            name="search"
            autoComplete="off"
            aria-label="Search projects"
            placeholder="Search projects…"
            title="Search (Ctrl+F)"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setFocusId(null); // a copy the search hid is not focused later, when the search changes
            }}
            onKeyDown={onSearchKey}
          />
        </div>
        <span className={styles.spacer} />
        {onUnsavedWork && unsaved > 0 && (
          <Button onClick={onUnsavedWork} data-opens="unsaved">
            <FileClock size={14} aria-hidden="true" />
            Unsaved work <span className={styles.count}>{unsaved}</span>
          </Button>
        )}
        <Button onClick={onOpenFolder} title="Open folder (Ctrl+O)" aria-label={narrow ? "Open folder…" : undefined}>
          <FolderOpen size={14} aria-hidden="true" />
          {!narrow && "Open folder…"}
        </Button>
        <Button onClick={() => zipInput.current?.click()} title="Import ZIP" aria-label={narrow ? "Import ZIP…" : undefined}>
          <FileArchive size={14} aria-hidden="true" />
          {!narrow && "Import ZIP…"}
        </Button>
        <input
          ref={zipInput}
          type="file"
          accept=".zip"
          hidden
          aria-label="Choose a ZIP to import"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = ""; // lets the same file be chosen again
            if (file) onImportZip(file);
          }}
        />
        <Button variant="primary" onClick={onNewProject} title="New project (Ctrl+N)" aria-label={narrow ? "New project" : undefined}>
          <Plus size={14} aria-hidden="true" />
          {!narrow && "New project"}
        </Button>
        <ThemeToggle />
        {onSettings && (
          <Button variant="ghost" aria-label="Settings" title="Settings" onClick={onSettings} data-opens="settings">
            <Settings size={14} aria-hidden="true" />
          </Button>
        )}
      </header>
      <BannerSlot />

      {error && (
        <Banner kind="error" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      )}

      <div className={styles.content}>
        {empty ? (
          <section className={styles.empty}>
            <h2>No projects yet</h2>
            <p>
              A project is a folder with your .tex files. Create a new one, or open a folder you already have; it stays
              where it is.
              {typeof defaultDir === "string" && <> New projects go in {defaultDir}.</>}
            </p>
            <div className={styles.emptyActions}>
              <Button variant="primary" onClick={onNewProject}>
                <Plus size={14} aria-hidden="true" />
                New project
              </Button>
              <Button onClick={onOpenFolder}>
                <FolderOpen size={14} aria-hidden="true" />
                Open folder…
              </Button>
              <Button onClick={() => zipInput.current?.click()}>
                <FileArchive size={14} aria-hidden="true" />
                Import ZIP…
              </Button>
            </div>
          </section>
        ) : noMatch ? (
          <p className={styles.noMatch}>No projects match “{query}”.</p>
        ) : (
          <table ref={body} className={styles.table} aria-label="Projects">
            <thead>
              <tr>
                <th scope="col" className={styles.pinCol}>
                  <span className={styles.srOnly}>Pinned</span>
                </th>
                <th scope="col">Name</th>
                <th scope="col">Folder</th>
                <th scope="col">Main file</th>
                <th scope="col">Last build</th>
                <th scope="col">Opened</th>
                <th scope="col">
                  <span className={styles.srOnly}>Actions</span>
                </th>
              </tr>
            </thead>
            {pinned.length > 0 && (
              <tbody>
                <tr>
                  <th scope="rowgroup" colSpan={7} className={styles.section}>
                    Pinned
                  </th>
                </tr>
                {pinned.map(renderRow)}
              </tbody>
            )}
            {recent.length > 0 && (
              <tbody>
                <tr>
                  <th scope="rowgroup" colSpan={7} className={styles.section}>
                    Recent
                  </th>
                </tr>
                {recent.map(renderRow)}
              </tbody>
            )}
          </table>
        )}
      </div>

      <span role="status" className={styles.srOnly}>
        {announcement}
      </span>

      <footer className={styles.statusBar}>
        <span className={styles.tex} role="status">
          {s.texChecking || (!s.tex && !s.texError) ? (
            "Checking TeX…"
          ) : !s.tex ? (
            <span title={s.texError ?? undefined}>Couldn't check TeX</span>
          ) : s.tex.ready ? (
            <>TeX ready: {texSummary(s.tex)}</>
          ) : (
            <>TeX not ready: {missing ? `${toolLabel(missing)} not found` : "a required tool is missing"}</>
          )}
        </span>
        <Button size="sm" variant="ghost" disabled={s.texChecking} onClick={() => attempt(s.recheckTex())}>
          <RefreshCw size={14} aria-hidden="true" />
          Re-check
        </Button>
        <span className={styles.spacer} />
        <span>
          {s.projects.length} {s.projects.length === 1 ? "project" : "projects"}
        </span>
      </footer>

      {managing?.kind === "rename" && <RenameDialog project={managing.project} onDone={() => setManaging(null)} />}
      {managing?.kind === "remove" && <RemoveDialog project={managing.project} onDone={() => setManaging(null)} />}
      {managing?.kind === "delete" && <DeleteDialog project={managing.project} onDone={() => setManaging(null)} />}

      <LocateDialog
        located={locating ? locating.path : null}
        onCancel={() => setLocating(null)}
        onChoose={relink}
      />
    </main>
  );
}
