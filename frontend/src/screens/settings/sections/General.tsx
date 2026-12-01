import { useEffect, useState } from "react";
import { api } from "../../../api/client";
import type { AppStatus, BuildCache } from "../../../api/types";
import { Button } from "../../../components/Button";
import { useProjects } from "../../../stores/projects";
import { useSettings } from "../../../stores/settings";
import { formatBytes } from "../../projects/format";
import { messageOf, numberControl, Row, SettingRow, selectControl, settingItem, textControl, type Section } from "../SettingRow";
import styles from "../Settings.module.css";

const folder = textControl();
const saveMode = selectControl([
  { value: "ask", label: "Ask where to save each time" },
  { value: "folder", label: "Always save to one folder" },
]);
const pdfFolder = textControl({ placeholder: "The project folder", emptyIsNull: true });
const BUILD_HELP = "Build files go here, in a folder per project. It can't be inside a project.";

/** Spec 5.2: why the default Build folder isn't the usual one in the app data folder. */
function why(reason: AppStatus["build_root_reason"], path: unknown): string | undefined {
  if (reason === "not ascii") {
    return `Build files are kept in ${String(path)}, because your user folder name has characters LaTeX tools can't use.`;
  }
  if (reason === "too long") {
    return `Build files are kept in ${String(path)}, because the path of your user folder is too long for LaTeX tools.`;
  }
  if (reason === "not yours" || reason === "not available") {
    return "Choose a Build folder. The usual one can't be used safely, so nothing can be built until you choose one.";
  }
  return undefined;
}

function BuildFolder() {
  const setting = useSettings((s) => s.values["general.output_root"]);
  const [reason, setReason] = useState<AppStatus["build_root_reason"]>(null);
  useEffect(() => {
    let live = true;
    api.get<AppStatus>("/app/status").then(
      (s) => live && setReason(s.build_root_reason ?? null),
      () => {},
    );
    return () => {
      live = false;
    };
  }, []);
  // Said only while the default is in use: a folder the user chose needs no reason.
  const note = setting?.source === "default" ? why(reason, setting.value) : undefined;
  return <SettingRow setting="general.output_root" label="Build folder" help={BUILD_HELP} note={note} control={folder} />;
}

/** Spec 5.2: how much the build files take, and Clear build files (never a project that is building or open). */
function BuildFiles() {
  const [bytes, setBytes] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const read = () => api.get<BuildCache>("/builds/cache").then((c) => setBytes(c.bytes));
  useEffect(() => {
    let live = true;
    api.get<BuildCache>("/builds/cache").then(
      (c) => live && setBytes(c.bytes),
      () => {},
    );
    return () => {
      live = false;
    };
  }, []);
  const [result, setResult] = useState("");
  function clear() {
    setError(null);
    setResult("");
    setClearing(true);
    api
      .post<{ freed: number }>("/builds/cache/clear")
      .then((r) => {
        setResult(r.freed > 0 ? `Freed ${formatBytes(r.freed)}.` : "Nothing to clear: open projects keep their build files.");
        return read();
      })
      .catch((e) => setError(messageOf(e)))
      .finally(() => setClearing(false));
  }
  return (
    <Row plain label="Build files" help="Kept so a project builds faster. Your PDFs, drafts and history are not touched." error={error}>
      {() => (
        <>
          <span className={styles.num}>{bytes === null ? "…" : formatBytes(bytes)}</span>
          <Button size="sm" disabled={clearing} onClick={clear}>
            Clear build files
          </Button>
          {/* Always present, so the result is announced when it appears. */}
          <span role="status" className={styles.status}>
            {result}
          </span>
        </>
      )}
    </Row>
  );
}

export const generalSection: Section = {
  id: "general",
  title: "General",
  items: [
    settingItem({
      setting: "general.default_project_dir",
      label: "Default project folder",
      help: "New projects go here.",
      control: folder,
    }),
    // Spec 5.3: Save PDF. This project can override both.
    settingItem({
      setting: "pdf.save_mode",
      label: "Saving PDFs",
      help: "Ask opens Windows' Save as in the project folder. Always saves without asking, replacing a PDF of the same name.",
      format: (v) => (v === "folder" ? "Always save to one folder" : "Ask where to save each time"),
      control: saveMode,
    }),
    settingItem({
      setting: "pdf.save_folder",
      label: "PDF folder",
      help: "Where Save PDF puts the file. Empty means the project folder.",
      format: (v) => (typeof v === "string" ? v : "The project folder"),
      control: pdfFolder,
      overrideWith: () => {
        const { projects, current } = useProjects.getState();
        return projects.find((p) => p.id === current)?.path ?? null;
      },
    }),
    { label: "Build folder", terms: BUILD_HELP, setting: "general.output_root", render: () => <BuildFolder /> },
    { label: "Build files", terms: "Clear build files size", render: () => <BuildFiles /> },
    settingItem({
      setting: "build.keep_days",
      label: "Clear build files after",
      help: "A project's build files are cleared after this many days without opening it.",
      format: (v) => `${String(v)} days`,
      control: numberControl({ min: 1, max: 365, unit: "days" }),
    }),
    settingItem({
      setting: "build.max_mb",
      label: "Limit build files to",
      help: "The projects opened longest ago are cleared first when the build files take more than this.",
      format: (v) => `${String(v)} MB`,
      control: numberControl({ min: 100, max: 100000, unit: "MB" }),
    }),
  ],
};
