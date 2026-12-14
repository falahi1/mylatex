import { Brush, Check, ChevronDown, House, PanelLeft, Play, Settings, Shield, SlidersHorizontal, Square } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { ProjectOut, RootCandidate } from "../../api/types";
import { Button } from "../../components/Button";
import { Kbd } from "../../components/Kbd";
import { Menu, type MenuItem } from "../../components/Menu";
import { ThemeToggle } from "../../components/ThemeToggle";
import { useBuild } from "../../stores/build";
import { useConnection } from "../../stores/connection";
import { useProjects } from "../../stores/projects";
import type { SettingsTarget } from "../settings/SettingsScreen";
import { SHORTCUTS } from "./keys";
import { ENGINES, type EngineId } from "./useEngine";
import styles from "./TopBar.module.css";

interface TopBarProps {
  project: ProjectOut;
  unsavedCount: number;
  filesVisible: boolean;
  engine: EngineId;
  onChooseEngine: (id: EngineId) => void;
  onToggleFiles: () => void;
  onCompile: () => void;
  onStop: () => void;
  onReviewTrust: () => void;
  onOpenSettings?: (target: SettingsTarget) => void;
}

const RECENT_LIMIT = 8;
const PAUSED = "Saving and compiling are paused while the app reconnects.";

function SaveBadge({ count }: { count: number }) {
  if (count === 0) {
    return (
      <span className={styles.save} role="status">
        <Check size={14} aria-hidden="true" className={styles.saved} />
        All saved
      </span>
    );
  }
  return (
    <span
      className={styles.save}
      role="status"
      title="Unsaved changes are kept as drafts on disk, so closing the window or a crash loses nothing. Ctrl+S or Compile writes the files."
    >
      <span className={styles.unsavedDot} aria-hidden="true" />
      {count} unsaved<span className={styles.draftKept}> · draft kept</span>
    </span>
  );
}

export function TopBar({
  project,
  unsavedCount,
  filesVisible,
  engine,
  onChooseEngine,
  onToggleFiles,
  onCompile,
  onStop,
  onReviewTrust,
  onOpenSettings,
}: TopBarProps) {
  const projects = useProjects((s) => s.projects);
  const building = useBuild((s) => s.state === "building");
  const pass = useBuild((s) => s.pass);
  const down = useConnection((s) => s.state === "down");
  const [roots, setRoots] = useState<RootCandidate[]>([]);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api
      .get<RootCandidate[]>(`/projects/${project.id}/analysis/roots`)
      .then((r) => live && setRoots(r))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [project.id]);

  function attempt(work: Promise<unknown>) {
    setProblem(null);
    work.catch((e) => setProblem(e instanceof Error ? e.message : "Something went wrong."));
  }

  const recent = [...projects]
    .filter((p) => !p.missing)
    .sort((a, b) => b.last_opened_at.localeCompare(a.last_opened_at))
    .slice(0, RECENT_LIMIT);
  const projectItems: MenuItem[] = [
    ...recent.map((p): MenuItem => ({
      label: p.name,
      icon: p.id === project.id ? Check : undefined,
      onSelect: () => p.id !== project.id && attempt(useProjects.getState().openInWindow(p.id, false)),
    })),
    "separator",
    { label: "All projects", icon: House, onSelect: () => useProjects.getState().closeProject() },
  ];

  const mainFile = project.default_root ?? roots[0]?.rel_path ?? "none";
  const candidates = roots.some((r) => r.rel_path === project.default_root) || !project.default_root
    ? roots.map((r) => r.rel_path)
    : [project.default_root, ...roots.map((r) => r.rel_path)];
  const mainItems: MenuItem[] = candidates.length
    ? candidates.map((path) => ({
        label: path,
        icon: path === project.default_root ? Check : undefined,
        onSelect: () => attempt(useProjects.getState().patchProject(project.id, { default_root: path })),
      }))
    : [{ label: "No main file found", onSelect: () => {} }];

  const engineLabel = ENGINES.find((e) => e.id === engine)?.label ?? engine;
  const engineItems: MenuItem[] = ENGINES.map((e) => ({
    label: e.label,
    icon: e.id === engine ? Check : undefined,
    onSelect: () => onChooseEngine(e.id),
  }));

  const cleanItems: MenuItem[] = [
    { label: "Clean build", icon: Brush, onSelect: () => attempt(useBuild.getState().clean()) },
    ...(onOpenSettings
      ? [{ label: "Compile settings", icon: SlidersHorizontal, onSelect: () => onOpenSettings({ scope: "project", section: "compile" }) }]
      : []),
  ];
  const passTool = pass ? (ENGINES.find((e) => e.id === pass.tool.toLowerCase())?.label ?? pass.tool) : null;

  return (
    <header className={styles.bar}>
      {building && <span className={styles.progress} data-progress="" aria-hidden="true" />}
      <Button variant="ghost" className={styles.icon} aria-label="All projects" title="All projects" onClick={() => useProjects.getState().closeProject()}>
        <House size={16} aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        className={styles.icon}
        aria-label="Files"
        aria-pressed={filesVisible}
        title={`Show or hide the files (${SHORTCUTS.toggleFiles})`}
        onClick={onToggleFiles}
      >
        <PanelLeft size={16} aria-hidden="true" />
      </Button>
      <Menu
        label={`Project: ${project.name}`}
        align="start"
        items={projectItems}
        triggerClassName={styles.projectName}
        triggerContent={
          <>
            <span className={styles.truncate}>{project.name}</span>
            <ChevronDown size={14} aria-hidden="true" />
          </>
        }
      />
      <span className={styles.divider} aria-hidden="true" />
      <Menu
        label={`Main file: ${mainFile}`}
        align="start"
        items={mainItems}
        triggerContent={
          <>
            <span className={styles.meta}>Main</span>
            <span className={`${styles.truncate} ${styles.mono}`}>{mainFile}</span>
            <ChevronDown size={14} aria-hidden="true" />
          </>
        }
      />
      <Menu
        label={`Engine: ${engineLabel}`}
        align="start"
        items={engineItems}
        triggerContent={
          <>
            <span>{engineLabel}</span>
            <ChevronDown size={14} aria-hidden="true" />
          </>
        }
      />
      {building ? (
        <>
          <Button variant="danger" className={styles.compile} title={`Stop (${SHORTCUTS.stop})`} onClick={onStop}>
            <Square size={14} aria-hidden="true" />
            Stop
            <Kbd className={styles.hint}>{SHORTCUTS.stop}</Kbd>
          </Button>
          <span className={styles.pass} role="status">
            {pass && passTool ? `${passTool} · pass ${pass.n}` : "Starting…"}
          </span>
        </>
      ) : (
        <span className={styles.split}>
          <Button
            variant="primary"
            className={styles.compileMain}
            disabled={down}
            title={down ? PAUSED : `Compile (${SHORTCUTS.compile})`}
            onClick={onCompile}
          >
            <Play size={14} aria-hidden="true" />
            Compile
            <Kbd className={styles.hint}>{SHORTCUTS.compile}</Kbd>
          </Button>
          <Menu
            label="Compile options"
            disabled={down}
            triggerTitle={down ? PAUSED : undefined}
            align="start"
            items={cleanItems}
            triggerClassName={styles.chevron}
            triggerContent={<ChevronDown size={14} aria-hidden="true" />}
          />
        </span>
      )}
      {problem && (
        <span className={styles.problem} role="alert">
          {problem}
        </span>
      )}
      <span className={styles.spacer} />
      {project.trust === "restricted" && (
        <Button className={styles.restricted} title="This project is restricted. Review and trust…" onClick={onReviewTrust}>
          <Shield size={14} aria-hidden="true" />
          Restricted
        </Button>
      )}
      <SaveBadge count={unsavedCount} />
      <ThemeToggle />
      {onOpenSettings && (
        <Button variant="ghost" aria-label="Settings" title="Settings" onClick={() => onOpenSettings({ scope: "all" })} data-opens="settings">
          <Settings size={14} aria-hidden="true" />
        </Button>
      )}
    </header>
  );
}
