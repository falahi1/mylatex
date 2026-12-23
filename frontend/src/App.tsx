import { useEffect, useRef, useState } from "react";
import type { ProjectOut } from "./api/types";
import { ImportZipDialog } from "./screens/projects/ImportZipDialog";
import { NewProjectDialog } from "./screens/projects/NewProjectDialog";
import { OpenFolderFlow } from "./screens/projects/OpenFolderFlow";
import { EditorScreen, type EditorCommands } from "./screens/editor/EditorScreen";
import { registerKeys, scaleKeys } from "./screens/editor/keys";
import { ProjectList } from "./screens/projects/ProjectList";
import { UnsavedWork } from "./screens/unsaved/UnsavedWork";
import { SettingsScreen, type SettingsTarget } from "./screens/settings/SettingsScreen";
import { stepProblem } from "./problems";
import { folderToOpen, restoreWindow } from "./restore";
import { BannerSlot } from "./screens/BannerSlot";
import { Notices } from "./screens/Notices";
import { useAppNotices } from "./stores/appNotices";
import { compileProject, stopBuild } from "./stores/build";
import { useConnection } from "./stores/connection";
import { openFile, saveActive, saveAllTabs } from "./stores/editor";
import { useProjects } from "./stores/projects";
import { startUpdateWatch } from "./update";
import styles from "./App.module.css";

const COMMANDS: EditorCommands = {
  onCompile: compileProject,
  onStop: stopBuild,
  onSave: saveActive,
  onSaveAll: saveAllTabs,
  onNextProblem: () => stepProblem(1),
  onPreviousProblem: () => stepProblem(-1),
  onOpenFile: openFile,
};

export default function App() {
  const state = useConnection((s) => s.state);
  const current = useProjects((s) => s.current);
  const currentName = useProjects((s) => s.projects.find((p) => p.id === s.current)?.name);
  const currentMissing = useProjects((s) => s.projects.find((p) => p.id === s.current)?.missing ?? false);
  const down = state === "down";
  const [screen, setScreen] = useState<"list" | "unsaved" | "settings">("list");
  const [settingsAt, setSettingsAt] = useState<SettingsTarget>({ scope: "all" });
  // `mylatex <folder>` opens a window with ?open=: the Open folder flow opens that folder, in place of the restore.
  const [launchFolder, setLaunchFolder] = useState(folderToOpen);
  const [dialog, setDialog] = useState<"new" | "open" | { zip: File } | null>(launchFolder ? "open" : null);
  // Until this window's session has chosen its project, neither the list nor an editor shows (no flash of the list).
  const [starting, setStarting] = useState(true);
  const started = useRef(false);
  /** The control that opened Settings or Unsaved work; focus goes back to it (or its successor) on Back (WCAG 2.4.3). */
  const opener = useRef<{ el: Element | null; screen: "unsaved" | "settings" } | null>(null);

  function show(next: "unsaved" | "settings") {
    opener.current = { el: document.activeElement, screen: next };
    setScreen(next);
  }
  function openSettings(target: SettingsTarget) {
    setSettingsAt(target);
    show("settings");
  }
  const backToList = () => setScreen("list");

  function closeDialog() {
    setDialog(null);
    setLaunchFolder(null); // Open folder from the list later starts with the Windows dialog
  }

  function opened(p: ProjectOut) {
    closeDialog();
    void useProjects.getState().openInWindow(p.id, false).catch(() => {});
  }

  useEffect(() => {
    if (!down) return;
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [down]);

  useEffect(() => {
    document.title = current && currentName ? `${currentName} · MyLaTeX` : "MyLaTeX";
  }, [current, currentName]);

  // A project whose folder has gone shows in the list, in its missing state.
  useEffect(() => {
    if (current && currentMissing) useProjects.getState().closeProject();
  }, [current, currentMissing]);

  // Entering a project from Unsaved work leaves that screen; the list shows when the project is closed again.
  useEffect(() => {
    if (current) setScreen("list");
    opener.current = null; // the project's own screen takes the focus from here
  }, [current]);

  // Back from Settings or Unsaved work: the control that opened it, else the same control on the screen now shown
  // (the project list is drawn again), else that screen's heading.
  useEffect(() => {
    const o = opener.current;
    if (screen !== "list" || !o) return;
    opener.current = null;
    const el = o.el instanceof HTMLElement && o.el.isConnected ? o.el : document.querySelector<HTMLElement>(`[data-opens="${o.screen}"]`);
    (el ?? document.querySelector<HTMLElement>("main h1"))?.focus();
  }, [screen]);

  useEffect(() => registerKeys(scaleKeys()), []);

  // Files from Explorer go only onto the file tree (which accepts them first). Anywhere else the browser would open
  // the file in place of the app, so the drop is refused.
  useEffect(() => {
    const refuse = (e: DragEvent) => {
      if (!Array.from(e.dataTransfer?.types ?? []).includes("Files")) return;
      if (e.type === "dragover" && e.defaultPrevented) return; // the tree took it
      e.preventDefault();
      if (e.type === "dragover" && e.dataTransfer) e.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", refuse);
    window.addEventListener("drop", refuse);
    return () => {
      window.removeEventListener("dragover", refuse);
      window.removeEventListener("drop", refuse);
    };
  }, []);

  useEffect(() => startUpdateWatch(), []);

  // The start-up notices, read again after a reconnect: the backend may have started again, with notices of its own.
  useEffect(() => {
    const load = () => void useAppNotices.getState().load().catch(() => {});
    load();
    return useConnection.subscribe((s, prev) => {
      if (s.state === "connected" && prev.state !== "connected") load();
    });
  }, []);

  // The session's first window, or the project a window was opened with (?project=), comes back with its tabs.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void restoreWindow().finally(() => setStarting(false));
  }, []);

  return (
    <div className={styles.app}>
      {/* Each screen shows the banners (BannerSlot) under its own top bar (spec 12). */}
      {starting && !current ? (
        <main aria-busy="true" className={styles.starting}>
          <BannerSlot />
        </main>
      ) : current && !currentMissing ? (
        // Settings shows in place of the editor, which stays mounted so its tabs and undo history are kept.
        <>
          <EditorScreen
            key={current}
            projectId={current}
            commands={COMMANDS}
            hidden={screen === "settings"}
            onOpenSettings={openSettings}
          />
          {screen === "settings" && <SettingsScreen {...settingsAt} onBack={backToList} />}
        </>
      ) : screen === "unsaved" ? (
        <UnsavedWork onBack={backToList} />
      ) : screen === "settings" ? (
        <SettingsScreen {...settingsAt} onBack={backToList} />
      ) : (
        <ProjectList
          onNewProject={() => setDialog("new")}
          onOpenFolder={() => setDialog("open")}
          onImportZip={(zip) => setDialog({ zip })}
          onUnsavedWork={() => show("unsaved")}
          onSettings={() => openSettings({ scope: "all" })}
        />
      )}
      {dialog === "new" && <NewProjectDialog onClose={() => setDialog(null)} onCreated={opened} />}
      {dialog === "open" && (
        <OpenFolderFlow onClose={closeDialog} onOpened={opened} initialPath={launchFolder ?? undefined} />
      )}
      {dialog !== null && typeof dialog === "object" && (
        <ImportZipDialog file={dialog.zip} onClose={closeDialog} onOpened={opened} />
      )}
      <Notices />
    </div>
  );
}
