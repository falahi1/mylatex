import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { startAgentWindow } from "../../agent/requests";
import { useAgent } from "../../agent/store";
import type { Layout } from "../../api/types";
import { Banner } from "../../components/Banner";
import { requestShowCursor } from "../../pdf/showInPdf";
import { syncMarkers, useProblemsUi } from "../../problems";
import { sessionTabsOf, useRestore } from "../../restore";
import { useBuild } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { useProjects, useSelection } from "../../stores/projects";
import { useSession } from "../../stores/session";
import { useSettings } from "../../stores/settings";
import { BannerSlot } from "../BannerSlot";
import { NARROW_PX } from "../narrow";
import type { SettingsTarget } from "../settings/SettingsScreen";
import { BuildLog } from "./BuildLog";
import { ChangesTab } from "./ChangesTab";
import { CodeEditor, focusEditor } from "./CodeEditor";
import { CommandPalette, type PaletteCommand } from "./CommandPalette";
import { ConflictCopies } from "./ConflictCopies";
import { ConflictView } from "./ConflictView";
import { DeletedFileView } from "./DeletedFileView";
import { FileTree } from "./FileTree";
import { HistoryTab } from "./HistoryTab";
import { HistoryView } from "./HistoryView";
import { registerKeys, SHORTCUTS } from "./keys";
import { PdfPane } from "./PdfPane";
import { ProblemFilters, ProblemsPanel } from "./ProblemsPanel";
import { QuickOpen } from "./QuickOpen";
import { Splitter } from "./Splitter";
import { StatusBar } from "./StatusBar";
import { EDITOR_PANEL_ID, tabId, Tabs } from "./Tabs";
import { TopBar } from "./TopBar";
import { TrustDialog } from "./TrustDialog";
import { UncheckedView } from "./UncheckedView";
import { filesOf, useTree } from "./useTree";
import { useEngine } from "./useEngine";
import styles from "./EditorScreen.module.css";

/** What the editor shell's keys, menus and tree call (App wires them to the editor, build and problems). */
export interface EditorCommands {
  onCompile: () => void;
  onStop: () => void;
  onSave: () => void;
  onSaveAll: () => void;
  onNextProblem: () => void;
  onPreviousProblem: () => void;
  onOpenFile: (path: string) => void;
}

interface EditorScreenProps {
  projectId: string;
  commands: EditorCommands;
  /** Settings is shown in place of the editor, which stays mounted (tabs, undo history) with its keys off. */
  hidden?: boolean;
  onOpenSettings?: (target: SettingsTarget) => void;
}

export const DEFAULT_LAYOUT: Layout = {
  tree_px: 200,
  tree_visible: true,
  pdf_px: 0, // 0 means 42 % of the width
  bottom_px: 104,
  bottom_visible: true,
  bottom_user_set: false,
};

const TREE_MIN = 120;
const TREE_MAX = 480;
const PDF_MIN = 240;
const BOTTOM_MIN = 48;
/** About 6 rows of problems: where the bottom panel opens when a build fails. */
const FAILED_BOTTOM_PX = 196;
const BOTTOM_TABS = [
  { id: "problems", label: "Problems" },
  { id: "log", label: "Build log" },
  { id: "history", label: "History" },
] as const;
type BottomTab = (typeof BOTTOM_TABS)[number]["id"] | "changes";

export function EditorScreen({ projectId, commands, hidden = false, onOpenSettings }: EditorScreenProps) {
  const project = useProjects((s) => s.projects.find((p) => p.id === projectId));
  const selected = useSelection(projectId);
  // Spec 3.1: the profile is named where its main file has more than one.
  const profileNote = (selected.mainFile?.profiles.length ?? 0) > 1 ? (selected.profile?.name ?? null) : null;
  const [layout, setLayout] = useState<Layout>(DEFAULT_LAYOUT);
  const [restored, setRestored] = useState(false);
  const [narrowTree, setNarrowTree] = useState(false);
  const [dialog, setDialog] = useState<"quick" | "palette" | "trust" | null>(null);
  const [pdfMeasured, setPdfMeasured] = useState(0);
  const [narrow, setNarrow] = useState(false);
  const [chosenTab, setBottomTab] = useState<BottomTab>("problems");
  const root = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const centre = useRef<HTMLDivElement>(null);
  const pdf = useRef<HTMLElement>(null);
  const { tree, error: treeError, reload } = useTree(projectId);
  const { engine } = useEngine(projectId);
  // A string, so typing (which changes the tabs on every key) doesn't re-render the whole shell.
  // Closed tabs with unsaved edits count too: their text is kept and Compile saves it.
  const unsavedKey = useEditor((s) => [...s.tabs.filter((t) => t.unsaved).map((t) => t.path), ...s.closedUnsaved].join("\n"));
  const unsavedPaths = useMemo(() => new Set(unsavedKey ? unsavedKey.split("\n") : []), [unsavedKey]);
  const hasTabs = useEditor((s) => s.tabs.length > 0);
  const activeTab = (s: ReturnType<typeof useEditor.getState>) => s.tabs.find((t) => t.path === s.active);
  const active = useEditor((s) => s.active);
  const activeState = useEditor((s) => activeTab(s)?.state ?? null);
  const line = useEditor((s) => activeTab(s)?.cursor.line);
  const column = useEditor((s) => activeTab(s)?.cursor.column);
  const encoding = useEditor((s) => activeTab(s)?.encoding);
  const eol = useEditor((s) => activeTab(s)?.eol);
  const editorError = useEditor((s) => s.error);
  const buildNotice = useBuild((s) => s.notice);
  // Spec 6.7: the Changes tab is there once an agent has connected to this project (or left changes pending).
  const agentSeen = useAgent((s) => s.connected || s.changes.length > 0);
  const pendingCount = useAgent((s) => s.changes.length);
  const bottomTabs = agentSeen ? [...BOTTOM_TABS, { id: "changes" as const, label: `Changes (${pendingCount})` }] : BOTTOM_TABS;
  const bottomTab = chosenTab === "changes" && !agentSeen ? "problems" : chosenTab;

  // Tabs belong to this project; leaving it sends their pending drafts (unless the window has already entered another).
  useEffect(() => {
    useEditor.getState().enter(projectId);
    return () => {
      if (useEditor.getState().projectId === projectId) useEditor.getState().leave();
    };
  }, [projectId]);

  // AI agents (spec 6.3, 6.5): the backend learns which files this window has open; agents' edits come here.
  useEffect(() => startAgentWindow(projectId), [projectId]);

  // The project's own settings (engine, wrapping, tab width, code size…) are in force while it is open.
  useEffect(() => {
    void useSettings.getState().loadProject(projectId).catch(() => {});
    return () => useSettings.getState().leaveProject(projectId);
  }, [projectId]);

  // The project's latest build comes back with it. A build starting opens the log; one failing opens Problems,
  // to about 6 rows unless the user has sized the panel.
  useEffect(() => {
    void useBuild.getState().enter(projectId);
    const stop = useBuild.subscribe((s, prev) => {
      if (s.state === prev.state) return;
      if (s.state === "building") setBottomTab("log");
      else if (s.state === "failed" && prev.state === "building") {
        setBottomTab("problems");
        setLayout((l) => (l.bottom_user_set ? l : { ...l, bottom_px: FAILED_BOTTOM_PX, bottom_visible: true }));
      }
    });
    return () => {
      stop();
      if (useBuild.getState().projectId === projectId) useBuild.getState().leave();
    };
  }, [projectId]);

  // The Changes tab appearing in this run opens the panel to the size a failed build gives Problems, unless the user has
  // sized it (once the saved sizes are back, so they don't overwrite it).
  const changesShown = useRef(false);
  useEffect(() => {
    if (!agentSeen || !restored || changesShown.current) return;
    changesShown.current = true;
    setLayout((l) => (l.bottom_user_set ? l : { ...l, bottom_px: FAILED_BOTTOM_PX, bottom_visible: true }));
  }, [agentSeen, restored]);

  // The latest build's problems mark the open files.
  useEffect(() => syncMarkers(), []);

  // Sizes come back from the session; nothing is written until they have.
  useEffect(() => {
    let live = true;
    useSession
      .getState()
      .load()
      .then((s) => {
        const saved = s?.windows.find((w) => w.project_id === projectId)?.layout;
        if (live && saved) setLayout(saved);
      })
      .catch(() => {})
      .finally(() => live && setRestored(true));
    return () => {
      live = false;
    };
  }, [projectId]);

  // The session gets the layout, and the tabs once this window's restore has finished (before, the saved list is kept).
  // Tab changes, cursor and scroll go through the session's 2 s throttle.
  const tabsReady = useRestore((s) => s.ready === projectId);
  useEffect(() => {
    if (!restored) return;
    const write = () => {
      const existing = useSession.getState().windows.find((w) => w.project_id === projectId);
      const tabs = tabsReady
        ? sessionTabsOf(useEditor.getState())
        : { tabs: existing?.tabs ?? [], active_tab: existing?.active_tab ?? null };
      useSession.getState().setWindow({ project_id: projectId, ...tabs, layout });
    };
    write();
    if (!tabsReady) return;
    let last = JSON.stringify(sessionTabsOf(useEditor.getState()));
    return useEditor.subscribe((s) => {
      if (s.projectId !== projectId) return; // leaving: the saved tabs stay for next time
      const now = JSON.stringify(sessionTabsOf(s));
      if (now === last) return;
      last = now;
      write();
    });
  }, [layout, restored, projectId, tabsReady]);

  // Narrow follows the editor's own width, which ui.scale (CSS zoom) shrinks, like the container queries do.
  useLayoutEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0;
      if (w > 0) setNarrow(w <= NARROW_PX);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [project?.id]);

  // The PDF starts at 42 %: measure it so the divider has a real size to move from.
  useLayoutEffect(() => {
    const el = pdf.current;
    if (!el || layout.pdf_px !== 0) return;
    const measure = () => setPdfMeasured(Math.round(el.getBoundingClientRect().width));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [layout.pdf_px, layout.tree_visible, layout.tree_px, narrowTree]);

  const treeVisible = narrow ? narrowTree : layout.tree_visible;
  const patch = (changes: Partial<Layout>) => setLayout((l) => ({ ...l, ...changes }));
  const toggleFiles = () => (narrow ? setNarrowTree((v) => !v) : patch({ tree_visible: !layout.tree_visible }));
  // In a narrow window the files open over the editor, as a drawer: picking a file or Esc closes it.
  const drawer = narrow && narrowTree;
  // The drawer goes away with the focus in it: a picked file takes the focus once it shows, Esc gives it to Files.
  const focusOnOpen = useRef<string | null>(null);
  const openFile = (path: string) => {
    const shown = useEditor.getState().active === path;
    commands.onOpenFile(path);
    if (!narrow) return;
    setNarrowTree(false);
    if (shown) focusEditor();
    else focusOnOpen.current = path;
  };
  useEffect(() => {
    if (!focusOnOpen.current || active !== focusOnOpen.current) return;
    focusOnOpen.current = null;
    if (activeState === "normal") focusEditor();
  }, [active, activeState]);
  useEffect(() => {
    if (!drawer || hidden) return;
    function onKey(e: KeyboardEvent) {
      // Not an Esc already used (a menu), typed in a name field (it cancels the name), or meant for a dialog.
      if (e.key !== "Escape" || e.defaultPrevented || e.target instanceof HTMLInputElement) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      setNarrowTree(false);
      root.current?.querySelector<HTMLElement>('button[aria-label="Files"]')?.focus();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer, hidden]);
  // History needs room for its versions: at the default height it shows none whole, so it opens as tall as a failed build does.
  const chooseTab = (id: BottomTab) => {
    setBottomTab(id);
    if (id === "history") setLayout((l) => (l.bottom_user_set ? l : { ...l, bottom_px: FAILED_BOTTOM_PX, bottom_visible: true }));
  };
  const toggleBottom = () => patch({ bottom_visible: !layout.bottom_visible });

  function switchTheme() {
    const dark = document.documentElement.classList.contains("dark");
    void useSettings.getState().patch("editor.theme", dark ? "light" : "dark").catch(() => {});
  }
  const allProjects = () => useProjects.getState().closeProject();

  useEffect(() =>
    hidden ? undefined : registerKeys({
      "Ctrl+B": toggleFiles,
      "Ctrl+J": toggleBottom,
      "Ctrl+Enter": commands.onCompile,
      "Ctrl+Shift+.": commands.onStop,
      "Ctrl+S": commands.onSave,
      F8: commands.onNextProblem,
      "Shift+F8": commands.onPreviousProblem,
      "Ctrl+P": () => setDialog("quick"),
      "Ctrl+Shift+P": () => setDialog("palette"),
      "Ctrl+Alt+J": requestShowCursor,
    }),
  );

  const paletteCommands: PaletteCommand[] = [
    { id: "compile", label: "Compile", kbd: SHORTCUTS.compile, run: commands.onCompile },
    { id: "stop", label: "Stop", kbd: SHORTCUTS.stop, run: commands.onStop },
    { id: "save", label: "Save", kbd: SHORTCUTS.save, run: commands.onSave },
    { id: "save-all", label: "Save all", run: commands.onSaveAll },
    { id: "files", label: "Toggle files", kbd: SHORTCUTS.toggleFiles, run: toggleFiles },
    { id: "bottom", label: "Toggle bottom panel", kbd: SHORTCUTS.toggleBottom, run: toggleBottom },
    { id: "next", label: "Go to next problem", kbd: SHORTCUTS.nextProblem, run: commands.onNextProblem },
    { id: "show-in-pdf", label: "Show in PDF", kbd: SHORTCUTS.showInPdf, run: requestShowCursor },
    { id: "projects", label: "All projects", run: allProjects },
    { id: "theme", label: "Switch theme", run: switchTheme },
  ];
  const files = useMemo(() => filesOf(tree?.root ?? null), [tree]);
  useEffect(() => useProblemsUi.getState().setFiles(files), [files]);
  const bibFiles = useMemo(() => files.filter((f) => f.toLowerCase().endsWith(".bib")), [files]);
  const connection = useConnection((s) => s.state);

  if (!project) return null;
  const pairName = project.default_root ? `${project.default_root}${profileNote ? ` (${profileNote})` : ""}` : "the main file";

  const clampPdf = (px: number) => {
    const room = (body.current?.clientWidth ?? 0) - (treeVisible && !drawer ? layout.tree_px : 0) - 320;
    return Math.max(PDF_MIN, room > PDF_MIN ? Math.min(px, room) : px);
  };
  const clampBottom = (px: number) => {
    const room = (centre.current?.clientHeight ?? 0) - 160;
    return Math.max(BOTTOM_MIN, room > BOTTOM_MIN ? Math.min(px, room) : px);
  };

  return (
    <div ref={root} className={styles.root} data-connection={connection} hidden={hidden}>
      <TopBar
        project={project}
        unsavedCount={unsavedPaths.size}
        filesVisible={treeVisible}
        files={files}
        onToggleFiles={toggleFiles}
        onCompile={commands.onCompile}
        onStop={commands.onStop}
        onReviewTrust={() => setDialog("trust")}
        onOpenSettings={onOpenSettings}
      />
      <BannerSlot />
      <div ref={body} className={styles.body}>
        {treeVisible && (
          <>
            <aside aria-label="Files" className={drawer ? `${styles.tree} ${styles.drawer}` : styles.tree} style={{ width: layout.tree_px }}>
              <FileTree
                project={project}
                tree={tree}
                loadFailed={treeError}
                reload={reload}
                unsavedPaths={unsavedPaths}
                onOpenFile={openFile}
              />
            </aside>
            {!drawer && (
              <Splitter
                orientation="vertical"
                label="Resize files panel"
                value={layout.tree_px}
                min={TREE_MIN}
                grows="right"
                onChange={(px) => patch({ tree_px: Math.min(TREE_MAX, px) })}
                onReset={() => patch({ tree_px: DEFAULT_LAYOUT.tree_px })}
              />
            )}
          </>
        )}
        <div ref={centre} className={styles.centre}>
          <section aria-label="Editor" className={styles.editor}>
            <Tabs rootName={project.name} />
            {project.trust === "restricted" && (
              <Banner kind="warning" action={{ label: "Review and trust…", onClick: () => setDialog("trust") }}>
                Restricted project: its latexmkrc isn't run and shell escape is off.
              </Banner>
            )}
            {editorError && (
              <Banner kind="error" onDismiss={() => useEditor.getState().dismissError()}>
                {editorError}
              </Banner>
            )}
            {buildNotice && (
              <Banner kind="error" onDismiss={() => useBuild.getState().dismissNotice()}>
                {buildNotice}
              </Banner>
            )}
            {tree && tree.conflict_copies.length > 0 && (
              <ConflictCopies projectId={projectId} copies={tree.conflict_copies} onTrashed={() => void reload()} />
            )}
            {hasTabs ? (
              <div id={EDITOR_PANEL_ID} role="tabpanel" aria-labelledby={active ? tabId(active) : undefined} className={styles.panel}>
                {active && activeState === "conflict" && <ConflictView key={active} path={active} />}
                {active && activeState === "deleted" && <DeletedFileView key={active} path={active} />}
                {active && activeState === "unchecked" && <UncheckedView key={active} path={active} />}
                {active && activeState === "history" && <HistoryView key={active} path={active} />}
                {/* Kept mounted so every tab keeps its undo history; hidden while a choice or a Retry comes first. */}
                <CodeEditor hidden={activeState === "conflict" || activeState === "unchecked" || activeState === "history"} />
              </div>
            ) : (
              <p className={styles.empty}>No file open. Choose one in the files panel, or press Ctrl+P.</p>
            )}
          </section>
          {layout.bottom_visible && (
            <>
              <Splitter
                orientation="horizontal"
                label="Resize problems panel"
                value={layout.bottom_px}
                min={BOTTOM_MIN}
                grows="up"
                onChange={(px) => patch({ bottom_px: clampBottom(px), bottom_user_set: true })}
                onReset={() => patch({ bottom_px: DEFAULT_LAYOUT.bottom_px, bottom_user_set: false })}
              />
              <section aria-label="Problems and build output" className={styles.bottom} style={{ height: layout.bottom_px }}>
                <div className={styles.header}>
                <div role="tablist" aria-label="Bottom panel" className={styles.tabs}>
                  {bottomTabs.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      role="tab"
                      id={`bottom-tab-${t.id}`}
                      aria-selected={bottomTab === t.id}
                      aria-controls="bottom-panel"
                      tabIndex={bottomTab === t.id ? 0 : -1}
                      className={styles.tab}
                      onClick={() => chooseTab(t.id)}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                  {bottomTab === "problems" && <ProblemFilters />}
                </div>
                <div id="bottom-panel" role="tabpanel" aria-labelledby={`bottom-tab-${bottomTab}`} className={styles.bottomPanel}>
                  {bottomTab === "problems" && (
                    <ProblemsPanel
                      project={project}
                      bibFiles={bibFiles}
                      rootName={pairName}
                      onTrust={() => setDialog("trust")}
                      onShowLog={() => setBottomTab("log")}
                    />
                  )}
                  {bottomTab === "log" && <BuildLog rootName={pairName} />}
                  {bottomTab === "history" && <HistoryTab />}
                  {bottomTab === "changes" && <ChangesTab />}
                </div>
              </section>
            </>
          )}
        </div>
        <Splitter
          orientation="vertical"
          label="Resize PDF preview"
          value={layout.pdf_px || pdfMeasured}
          min={PDF_MIN}
          grows="left"
          onChange={(px) => patch({ pdf_px: clampPdf(px) })}
          onReset={() => patch({ pdf_px: DEFAULT_LAYOUT.pdf_px })}
        />
        <section
          ref={pdf}
          aria-label="PDF preview"
          className={styles.pdf}
          style={{ width: layout.pdf_px > 0 ? layout.pdf_px : "42%" }}
        >
          <PdfPane rootName={project.default_root} profileName={profileNote} />
        </section>
      </div>
      <StatusBar
        engine={engine}
        cursor={line !== undefined && column !== undefined ? { line, column } : undefined}
        encoding={encoding?.toUpperCase()}
        eol={eol?.toUpperCase()}
      />
      {dialog === "quick" && <QuickOpen files={files} onOpenFile={commands.onOpenFile} onClose={() => setDialog(null)} />}
      {dialog === "palette" && <CommandPalette commands={paletteCommands} onClose={() => setDialog(null)} />}
      {dialog === "trust" && <TrustDialog project={project} onClose={() => setDialog(null)} />}
    </div>
  );
}
