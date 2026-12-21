import { ChevronRight, CircleAlert, Info, TriangleAlert, type LucideIcon } from "lucide-react";
import { useId, useState } from "react";
import { api } from "../../api/client";
import type { Problem, ProblemAction, ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Menu } from "../../components/Menu";
import { goToProblem, groupProblems, isJumpable, resolveIn, rowAction, useProblemsUi, visibleProblems, type Severity } from "../../problems";
import { useBuild } from "../../stores/build";
import { openFile, useEditor } from "../../stores/editor";
import { selectionOf, useProjects } from "../../stores/projects";
import { notify } from "../Notices";
import { SHORTCUTS } from "./keys";
import { engineLabelOf } from "./useEngine";
import styles from "./ProblemsPanel.module.css";

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");

const SEVERITIES: { id: Severity; label: string; Icon: LucideIcon }[] = [
  { id: "error", label: "Errors", Icon: CircleAlert },
  { id: "warning", label: "Warnings", Icon: TriangleAlert },
  { id: "info", label: "Info", Icon: Info },
];
/** An opened Typesetting group lists this many rows first; a report can have hundreds. */
const TYPESETTING_SHOWN = 100;
const ICON_LABEL: Record<string, string> = { error: "Error", warning: "Warning", info: "Info" };

/** The three filter toggles with their counts, for the bottom panel's header. */
export function ProblemFilters() {
  const problems = useBuild((s) => s.problems);
  const filters = useProblemsUi((s) => s.filters);
  const toggle = useProblemsUi((s) => s.toggle);
  return (
    <div role="group" aria-label="Show problems" className={styles.filters}>
      {SEVERITIES.map(({ id, label, Icon }) => {
        const count = problems.filter((p) => p.severity === id).length;
        return (
          <button
            key={id}
            type="button"
            aria-pressed={filters[id]}
            aria-label={`${label} ${count}`}
            title={`${filters[id] ? "Hide" : "Show"} ${label.toLowerCase()}`}
            className={`${styles.filter} ${styles[id]}`}
            onClick={() => toggle(id)}
          >
            <Icon size={14} aria-hidden="true" />
            <span aria-hidden="true">{count}</span>
          </button>
        );
      })}
    </div>
  );
}

interface ProblemsPanelProps {
  project: ProjectOut;
  /** The project's .bib files, for the citation actions. */
  bibFiles: string[];
  /** The main file's name for the empty-state sentence. */
  rootName: string;
  onTrust: () => void;
  /** Switches the bottom panel to the Build log. */
  onShowLog: () => void;
}

export function ProblemsPanel({ project, bibFiles, rootName, onTrust, onShowLog }: ProblemsPanelProps) {
  const state = useBuild((s) => s.state);
  const finished = useBuild((s) => s.finished);
  const problems = useBuild((s) => s.problems);
  const filters = useProblemsUi((s) => s.filters);
  const current = useProblemsUi((s) => s.current);
  const files = useProblemsUi((s) => s.files);
  const tabKey = useEditor((s) => s.tabs.map((t) => t.path).join("\n"));
  const [toggled, setToggled] = useState<Set<Problem>>(new Set());
  const [typesettingOpen, setTypesettingOpen] = useState(false);
  const [typesettingAll, setTypesettingAll] = useState(false);
  const [install, setInstall] = useState<{ file: string; busy: boolean } | null>(null);
  const ids = useId();

  if (state === "never" && !problems.length) {
    return (
      <p className={styles.empty}>
        No builds yet. Press {SHORTCUTS.compile} to compile {rootName}.
      </p>
    );
  }
  if (state === "building") return <p className={styles.empty}>Building…</p>;

  const resolve = resolveIn([...(tabKey ? tabKey.split("\n") : []), ...files]);
  const groups = groupProblems(visibleProblems(problems, filters));
  const typesetting = groups.find((g) => g.typesetting);
  const fileGroups = groups.filter((g) => !g.typesetting);

  async function runInstall(file: string) {
    setInstall({ file, busy: true });
    try {
      await api.post("/tex/packages/install", { file });
      setInstall(null);
      void useBuild.getState().compile();
    } catch (e) {
      setInstall(null);
      useBuild.setState({ notice: `Could not install ${file}: ${messageOf(e)}` });
    }
  }

  /**
   * Spec 3.3: fixes the engine of the profile the build used (an agent's build may be of another profile than the
   * selected one), compiles it, and offers Undo, which restores the previous value (Automatic or a fixed engine)
   * without compiling.
   */
  async function switchEngine(engine: "xelatex" | "lualatex") {
    const profileId = useBuild.getState().pair?.profileId ?? selectionOf(project).profile?.id;
    const profile = project.main_files.flatMap((m) => m.profiles).find((x) => x.id === profileId);
    if (!profile) return;
    const previous = profile.engine;
    const refresh = () => void useProjects.getState().refresh(project.id).catch(() => {});
    try {
      await api.patch(`/profiles/${profile.id}`, { engine });
    } catch (e) {
      useBuild.setState({ notice: messageOf(e) });
      return;
    }
    refresh();
    void useBuild.getState().compile(profile.id);
    notify({
      text: `The ${profile.name} profile now uses ${engineLabelOf(engine)}.`,
      action: {
        label: "Undo",
        onClick: () =>
          void api
            .patch(`/profiles/${profile.id}`, { engine: previous })
            .then(refresh)
            .catch((e) => notify({ text: messageOf(e) })),
      },
    });
  }

  const actionButton = (a: ProblemAction, key: number) =>
    a.kind === "use_engine" ? (
      <Button key={key} size="sm" className={styles.action} onClick={() => void switchEngine(a.engine)}>
        Use {engineLabelOf(a.engine)}
      </Button>
    ) : (
      <Button key={key} size="sm" className={styles.action} onClick={onTrust}>
        Allow shell commands for this project
      </Button>
    );

  const ctx = {
    project,
    bibFiles,
    install: (file: string) => setInstall({ file, busy: false }),
    open: openFile,
    trust: onTrust,
    retry: () => void useBuild.getState().compile(),
  };
  const flip = (p: Problem) =>
    setToggled((s) => {
      const next = new Set(s);
      if (!next.delete(p)) next.add(p);
      return next;
    });

  function row(p: Problem, n: string) {
    // The backend's actions for the problem take the place of the row's own.
    const actions = p.actions ?? [];
    const action = actions.length ? null : rowAction(p, ctx);
    const jump = isJumpable(p, resolve);
    // A problem the log doesn't place in a file has its location in the log lines, so they show at once.
    const open = (!p.file && p.raw_excerpt !== "") !== toggled.has(p);
    const Icon = SEVERITIES.find((s) => s.id === p.severity)?.Icon ?? Info;
    const body = (
      <>
        <Icon size={14} role="img" aria-label={ICON_LABEL[p.severity] ?? p.severity} className={`${styles.icon} ${styles[p.severity] ?? ""}`} />
        <span className={styles.line}>{p.line ?? ""}</span>
        <span className={styles.message} title={p.message}>
          {p.message}
        </span>
      </>
    );
    return (
      <li key={n} className={styles.row} aria-current={current === p ? "true" : undefined}>
        <div className={styles.rowMain}>
          {jump ? (
            <button type="button" className={`${styles.main} ${styles.jump}`} onClick={() => goToProblem(p)}>
              {body}
            </button>
          ) : (
            <div className={styles.main}>{body}</div>
          )}
          {actions.map(actionButton)}
          {action &&
            (action.choices ? (
              <Menu
                label={action.label}
                align="end"
                triggerContent={action.label}
                triggerClassName={styles.action}
                items={action.choices.map((c) => ({ label: c.label, onSelect: c.run }))}
              />
            ) : (
              <Button size="sm" className={styles.action} onClick={action.run}>
                {action.label}
              </Button>
            ))}
          {p.raw_excerpt && (
            <button
              type="button"
              className={styles.chevron}
              aria-expanded={open}
              aria-controls={`${ids}-${n}`}
              aria-label={open ? "Hide log lines" : "Show log lines"}
              onClick={() => flip(p)}
            >
              <ChevronRight size={14} aria-hidden="true" className={open ? styles.turned : undefined} />
            </button>
          )}
        </div>
        {p.explanation && <p className={styles.explanation}>{p.explanation.text}</p>}
        {open && p.raw_excerpt && (
          <pre id={`${ids}-${n}`} className={styles.excerpt}>
            {p.raw_excerpt}
          </pre>
        )}
      </li>
    );
  }

  const rows = (items: Problem[], key: string) => <ul className={styles.rows}>{items.map((p, i) => row(p, `${key}-${i}`))}</ul>;

  return (
    <div className={styles.panel}>
      {fileGroups.length === 0 &&
        (state === "built" && finished ? (
          <p className={styles.empty}>
            {`No errors or warnings · built at ${clock(finished.at)} in ${seconds(finished.durationMs)}`}
          </p>
        ) : problems.length > 0 ? (
          <p className={styles.empty}>No problems to show. Turn a filter back on above.</p>
        ) : (
          <p className={styles.empty}>
            The build failed without a specific problem. See the Build log.{" "}
            <Button size="sm" onClick={onShowLog}>
              Show Build log
            </Button>
          </p>
        ))}
      <ul aria-label="Problems" className={styles.groups}>
        {fileGroups.map((g, gi) => (
          <li key={g.file ?? "none"} className={styles.group}>
            <div className={styles.groupHead}>
              <span className={styles.groupName} title={g.file ?? undefined}>
                {g.file ?? "Build output"}
              </span>
              <span className={styles.count}>{g.items.length}</span>
            </div>
            {rows(g.items, `f${gi}`)}
          </li>
        ))}
        {typesetting && (
          <li className={styles.group}>
            <button
              type="button"
              className={styles.groupToggle}
              aria-expanded={typesettingOpen}
              aria-controls={`${ids}-typesetting`}
              onClick={() => setTypesettingOpen((v) => !v)}
            >
              <ChevronRight size={14} aria-hidden="true" className={typesettingOpen ? styles.turned : undefined} />
              Typesetting · {typesetting.items.length}
            </button>
            <div id={`${ids}-typesetting`}>
              {typesettingOpen && rows(typesettingAll ? typesetting.items : typesetting.items.slice(0, TYPESETTING_SHOWN), "t")}
              {typesettingOpen && !typesettingAll && typesetting.items.length > TYPESETTING_SHOWN && (
                <Button size="sm" className={styles.showAll} onClick={() => setTypesettingAll(true)}>
                  Show all {typesetting.items.length}
                </Button>
              )}
            </div>
          </li>
        )}
      </ul>
      {install && (
        <Dialog
          title={`Install the package that provides ${install.file}?`}
          open
          closable={!install.busy}
          onClose={() => !install.busy && setInstall(null)}
          footer={
            <>
              {!install.busy && <Button onClick={() => setInstall(null)}>Cancel</Button>}
              <Button variant="primary" disabled={install.busy} onClick={() => void runInstall(install.file)}>
                Install
              </Button>
            </>
          }
        >
          <p className={styles.dialogText}>
            {install.busy ? `Installing ${install.file}…, this can take a minute` : `MiKTeX will install it, then ${project.name} is compiled again.`}
          </p>
        </Dialog>
      )}
    </div>
  );
}
