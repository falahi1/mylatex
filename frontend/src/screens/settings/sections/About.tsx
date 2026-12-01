import { FileText, FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { api, ApiError } from "../../../api/client";
import type { AppStatus } from "../../../api/types";
import { Button } from "../../../components/Button";
import { messageOf, Row, type Section } from "../SettingRow";
import styles from "../Settings.module.css";

/** The app's status, read each time the row shows; `failed` once the request failed, until `retry`. */
function useStatus() {
  const [status, setStatus] = useState<AppStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    api.get<AppStatus>("/app/status").then(
      (s) => live && setStatus(s),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [attempt]);
  return { status, failed, retry: () => setAttempt((n) => n + 1) };
}

/** The value, "…" while it is read, or "Unknown" with Retry when it couldn't be read. */
function StatusValue(props: { value: string | undefined; failed: boolean; retry: () => void; className: string; what: string }) {
  const { value, failed, retry, className, what } = props;
  if (value !== undefined) return <span className={className} translate="no">{value}</span>;
  if (!failed) return <span className={className}>…</span>;
  return (
    <>
      <span className={className}>Unknown</span>
      <Button size="sm" aria-label={`Retry reading the ${what}`} onClick={retry}>
        Retry
      </Button>
    </>
  );
}

function Version() {
  const { status, failed, retry } = useStatus();
  return <Row plain label="Version">{() => <StatusValue value={status?.version} failed={failed} retry={retry} className={styles.num} what="version" />}</Row>;
}

function DataFolder() {
  const { status, failed, retry } = useStatus();
  const [error, setError] = useState<string | null>(null);
  return (
    <Row plain label="App data folder" help="Drafts, file history, the project list and the log are kept here." error={error}>
      {() => (
        <>
          <StatusValue value={status?.data_dir} failed={failed} retry={retry} className={styles.path} what="app data folder" />
          <Button
            size="sm"
            onClick={() => {
              setError(null);
              api.post("/app/open-data-dir").catch((e) => setError(messageOf(e)));
            }}
          >
            <FolderOpen size={14} aria-hidden="true" />
            Open
          </Button>
        </>
      )}
    </Row>
  );
}

function Log() {
  const [error, setError] = useState<string | null>(null);
  return (
    <Row plain label="Log" help="What the app did, for when something went wrong." error={error}>
      {() => (
        <Button
          size="sm"
          onClick={() => {
            setError(null);
            api
              .post("/app/open-log")
              .catch((e) => setError(e instanceof ApiError && e.status === 404 ? "There is no log yet." : messageOf(e)));
          }}
        >
          <FileText size={14} aria-hidden="true" />
          Show log
        </Button>
      )}
    </Row>
  );
}

export const aboutSection: Section = {
  id: "about",
  title: "About and logs",
  items: [
    { label: "Version", render: () => <Version /> },
    { label: "App data folder", terms: "drafts history", render: () => <DataFolder /> },
    { label: "Log", terms: "Show log", render: () => <Log /> },
  ],
};
