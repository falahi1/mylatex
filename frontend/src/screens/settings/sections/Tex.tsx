import { CircleCheck, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../../api/client";
import { Button } from "../../../components/Button";
import { useProjects } from "../../../stores/projects";
import { shortVersion, toolLabel } from "../../projects/format";
import { messageOf, Row, settingItem, textControl, type Section } from "../SettingRow";
import styles from "../Settings.module.css";

/** The tools a build can't do without (backend tex/env.py _REQUIRED). */
const NEEDED = new Set(["latexmk", "pdflatex", "kpsewhich", "perl"]);
const LABELS: Record<string, string> = { xelatex: "XeLaTeX", lualatex: "LuaLaTeX", bibtex: "BibTeX", synctex: "SyncTeX", miktex: "MiKTeX" };
const AUTO_INSTALL: Record<string, string> = { never: "Never", ask: "Ask", always: "Always", unknown: "Unknown" };

const label = (name: string) => LABELS[name] ?? toolLabel(name);
const recheck = () => useProjects.getState().recheckTex();

function Tools() {
  const tex = useProjects((s) => s.tex);
  useEffect(() => {
    if (!useProjects.getState().tex) void useProjects.getState().loadTex().catch(() => {});
  }, []);
  const checking = useProjects((s) => s.texChecking);
  const texError = useProjects((s) => s.texError);
  if (!tex) return <p className={styles.help}>{texError && !checking ? `Couldn't check TeX: ${texError}` : "Checking TeX…"}</p>;
  return (
    <table className={styles.tools} aria-label="TeX tools">
      <thead>
        <tr>
          <th scope="col">Tool</th>
          <th scope="col">
            <span className={styles.srOnly}>Needed</span>
          </th>
          <th scope="col">Version</th>
          <th scope="col">Location</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(tex.tools).map(([name, t]) => (
          <tr key={name}>
            <th scope="row">{label(name)}</th>
            <td>{NEEDED.has(name) ? "Needed" : ""}</td>
            <td className={styles.num}>{t.path ? (shortVersion(t.version) ?? "–") : "–"}</td>
            <td className={styles.path} translate="no">
              {t.path ?? (
                <span className={NEEDED.has(name) ? styles.bad : undefined}>
                  {NEEDED.has(name) && <TriangleAlert size={14} aria-hidden="true" />} Not found
                </span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AutoInstall() {
  const value = useProjects((s) => s.tex?.auto_install);
  const ok = value === "never";
  return (
    <Row
      plain
      label="Install missing packages on the fly"
      help="Read from MiKTeX and shown here only. It must be Never: change it in MiKTeX Console. The app never changes MiKTeX's settings."
    >
      {() =>
        value === undefined ? null : (
          <span className={ok ? styles.good : styles.bad}>
            {ok ? <CircleCheck size={14} aria-hidden="true" /> : <TriangleAlert size={14} aria-hidden="true" />}
            {AUTO_INSTALL[value] ?? value}
          </span>
        )
      }
    </Row>
  );
}

function PackageList() {
  const tex = useProjects((s) => s.tex);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function refresh() {
    setBusy(true);
    setError(null);
    try {
      await api.post("/tex/packages/refresh-database");
      await recheck();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  const ok = tex?.package_db_ok;
  const texError = useProjects((s) => s.texError);
  const checking = useProjects((s) => s.texChecking);
  return (
    <Row plain label="Package list" error={error}>
      {() => (
        <>
          <span className={ok === false ? styles.bad : styles.status} role="status">
            {ok === false && <TriangleAlert size={14} aria-hidden="true" />}
            {!tex
              ? texError && !checking
                ? "Couldn't check TeX"
                : "Checking TeX…"
              : ok === true
                ? "MiKTeX's package list is ready."
                : ok === false
                  ? "MiKTeX's package list is missing."
                  : "No MiKTeX found."}
          </span>
          <Button size="sm" disabled={busy || !tex?.tools.miktex?.path} onClick={() => void refresh()}>
            {busy ? "Refreshing…" : "Refresh"}
          </Button>
        </>
      )}
    </Row>
  );
}

function Recheck() {
  const checking = useProjects((s) => s.texChecking);
  const at = useProjects((s) => s.tex?.checked_at);
  const [error, setError] = useState<string | null>(null);
  const clock = at ? new Date(at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false }) : null;
  return (
    <Row plain label="Check TeX" error={error}>
      {() => (
        <>
          <Button
            size="sm"
            disabled={checking}
            onClick={() => {
              setError(null);
              recheck().catch((e) => setError(messageOf(e)));
            }}
          >
            <RefreshCw size={14} aria-hidden="true" />
            Re-check
          </Button>
          <span className={styles.status} role="status">
            {checking ? "Checking TeX…" : clock ? `Last checked at ${clock}` : ""}
          </span>
        </>
      )}
    </Row>
  );
}

export const texSection: Section = {
  id: "tex",
  title: "TeX",
  items: [
    { label: "TeX tools", terms: "latexmk pdfLaTeX Perl Biber version location", render: () => <Tools /> },
    { label: "Install missing packages on the fly", terms: "MiKTeX auto-install", render: () => <AutoInstall /> },
    { label: "Package list", render: () => <PackageList /> },
    settingItem({
      setting: "tex.bin_dir",
      label: "TeX folder",
      help: "The folder with latexmk and pdflatex, if it isn't on PATH. Leave it empty to use PATH.",
      format: (v) => (typeof v === "string" ? v : "PATH"),
      control: textControl({ placeholder: "Found on PATH", emptyIsNull: true }),
      onStored: () => void recheck().catch(() => {}),
    }),
    { label: "Check TeX", terms: "Re-check", render: () => <Recheck /> },
  ],
};
