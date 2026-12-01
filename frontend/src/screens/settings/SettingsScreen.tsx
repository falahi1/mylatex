import { ArrowLeft, Search } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Button } from "../../components/Button";
import { useProjects } from "../../stores/projects";
import { useSettings } from "../../stores/settings";
import { BannerSlot } from "../BannerSlot";
import { aboutSection } from "./sections/About";
import { appearanceSection } from "./sections/Appearance";
import { compileSection } from "./sections/Compile";
import { editorSection } from "./sections/Editor";
import { generalSection } from "./sections/General";
import { previewSection } from "./sections/Preview";
import { projectSection } from "./sections/Project";
import { texSection } from "./sections/Tex";
import { ScopeContext, type Item, type SectionId, type SettingsScope } from "./SettingRow";
import styles from "./Settings.module.css";

export type { SectionId, SettingsScope };

/** Where Settings opens: a scope, and optionally a section to show first. */
export interface SettingsTarget {
  scope: SettingsScope;
  section?: SectionId;
}

const SECTIONS = [projectSection, appearanceSection, generalSection, editorSection, compileSection, previewSection, texSection, aboutSection];
const headingId = (id: SectionId) => `settings-${id}`;

function showSection(id: SectionId): boolean {
  const heading = document.getElementById(headingId(id));
  if (!heading) return false;
  heading.scrollIntoView?.({ block: "start" });
  heading.focus();
  return true;
}

/** Spec 11: opens in place of the current screen; Back or Esc returns. */
export function SettingsScreen({ scope: initialScope, section, onBack }: SettingsTarget & { onBack: () => void }) {
  const projectId = useProjects((s) => s.current);
  const projectName = useProjects((s) => s.projects.find((p) => p.id === s.current)?.name);
  const values = useSettings((s) => s.values);
  const [chosen, setChosen] = useState<SettingsScope>(initialScope);
  const [query, setQuery] = useState("");
  const pending = useRef<SectionId | null>(section ?? null);
  const heading = useRef<HTMLHeadingElement>(null);
  const scope: SettingsScope = projectId ? chosen : "all";
  const loaded = Object.keys(values).length > 0;
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const { load, loadProject } = useSettings.getState();
    setFailed(false);
    void load().catch(() => setFailed(true));
    if (projectId) void loadProject(projectId).catch(() => {});
  }, [projectId, attempt]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector('[aria-modal="true"]')) onBack();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onBack]);

  // Entering Settings: its heading has the focus, unless a section was asked for (that one gets it below).
  useEffect(() => {
    if (!section) heading.current?.focus();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- on entry only

  // The section asked for gets the focus once it has rendered (its rows need the settings).
  useEffect(() => {
    if (pending.current && showSection(pending.current)) pending.current = null;
  });

  const inScope = (item: Item) => {
    const shownIn = item.scope ?? (item.setting ? "both" : "all");
    if (shownIn === "both") return scope === "all" || values[item.setting!]?.project_override === true;
    return shownIn === scope;
  };
  const q = query.trim().toLowerCase();
  const matches = (item: Item) => !q || item.label.toLowerCase().includes(q) || (item.terms ?? "").toLowerCase().includes(q);
  const shown = SECTIONS.map((s) => ({ ...s, items: s.items.filter((i) => inScope(i) && matches(i)) })).filter((s) => s.items.length > 0);

  return (
    <main className={styles.screen}>
      <header className={styles.header}>
        <Button onClick={onBack} title="Back (Esc)">
          <ArrowLeft size={14} aria-hidden="true" />
          Back
        </Button>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          Settings
        </h1>
        <div className={styles.search}>
          <Search size={14} aria-hidden="true" />
          <input
            type="search"
            name="settings-search"
            autoComplete="off"
            aria-label="Search settings"
            placeholder="Search settings…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <span className={styles.spacer} />
        {projectId && (
          <div role="radiogroup" aria-label="Settings for" className={styles.scope}>
            <label>
              <input type="radio" name="settings-scope" checked={scope === "all"} onChange={() => setChosen("all")} />
              All projects
            </label>
            <label>
              <input type="radio" name="settings-scope" checked={scope === "project"} onChange={() => setChosen("project")} />
              <span className={styles.truncate}>This project: {projectName}</span>
            </label>
          </div>
        )}
      </header>
      <BannerSlot />

      <div className={styles.body}>
        <nav aria-label="Settings sections" className={styles.nav}>
          <ul>
            {shown.map((s) => (
              <li key={s.id}>
                <button type="button" onClick={() => showSection(s.id)}>
                  {s.title}
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <div className={styles.content}>
          <ScopeContext.Provider value={scope}>
            {!loaded && failed ? (
              <p className={styles.empty}>
                Settings couldn't be loaded.{" "}
                <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
                  Retry
                </Button>
              </p>
            ) : !loaded ? (
              <p className={styles.empty}>Loading settings…</p>
            ) : shown.length === 0 ? (
              <p className={styles.empty}>No settings match “{query}”.</p>
            ) : (
              shown.map((s) => (
                <section key={s.id} aria-labelledby={headingId(s.id)} className={styles.section}>
                  <h2 id={headingId(s.id)} tabIndex={-1} className={styles.sectionTitle}>
                    {s.title}
                  </h2>
                  {s.items.map((i) => (
                    <Fragment key={i.label}>{i.render()}</Fragment>
                  ))}
                </section>
              ))
            )}
          </ScopeContext.Provider>
        </div>
      </div>
    </main>
  );
}
