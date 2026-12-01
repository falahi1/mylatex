import { MergeView } from "@codemirror/merge";
import { TriangleAlert } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api, ApiError } from "../../api/client";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { useEditor, type TextFileOut } from "../../stores/editor";
import { message, nameOf, query } from "../../stores/editorShared";
import { useSettings } from "../../stores/settings";
import { readOnlyLatex, syncWrap } from "./latex";
import { draftTime, RecoveryHeader } from "./RecoveryHeader";
import { copyName, SaveCopyDialog } from "./SaveCopyDialog";
import styles from "./Recovery.module.css";

/** Your text and the file on disk side by side, changed lines tinted; both read-only. */
export function Merge({
  name,
  mine,
  disk,
  mineLabel,
  diskLabel = `${name} on disk`,
}: {
  name: string;
  mine: string;
  disk: string;
  mineLabel: string;
  diskLabel?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const view = new MergeView({
      a: { doc: mine, extensions: readOnlyLatex(`${mineLabel} of ${name}`) },
      b: { doc: disk, extensions: readOnlyLatex(diskLabel) },
      parent: host.current!,
      highlightChanges: false,
      gutter: false,
    });
    const stop = useSettings.subscribe(() => {
      syncWrap(view.a);
      syncWrap(view.b);
    });
    return () => {
      stop();
      view.destroy();
    };
  }, [name, mine, disk, mineLabel, diskLabel]);
  return <div ref={host} className={styles.mergeHost} />;
}

/**
 * Spec 9 conflict: the file changed outside the app while this tab had unsaved text (a restored draft, or a 409 on save).
 * Nothing is written until you choose.
 */
export function ConflictView({ path }: { path: string }) {
  const projectId = useEditor((s) => s.projectId);
  const mine = useEditor((s) => s.tabs.find((t) => t.path === path)?.text ?? "");
  const draftAt = useEditor((s) => s.tabs.find((t) => t.path === path)?.draftAt ?? null);
  const [disk, setDisk] = useState<TextFileOut | null>(null);
  const [reads, setReads] = useState(0);
  const [readError, setReadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copying, setCopying] = useState(false);
  const headingId = useId();
  const name = nameOf(path);
  const when = draftAt ? draftTime(draftAt) : null;

  useEffect(() => {
    if (!projectId) return;
    let live = true;
    setReadError(null);
    api.get<TextFileOut>(`/projects/${projectId}/file?path=${query(path)}`).then(
      (f) => live && setDisk(f),
      (e: unknown) => {
        if (!live) return;
        if (e instanceof ApiError && e.code === "not_found") useEditor.getState().markDeleted(path);
        else setReadError(`Couldn't read ${name} on disk: ${message(e)}.`);
      },
    );
    return () => {
      live = false;
    };
  }, [projectId, path, name, reads]);

  async function run(job: () => Promise<void>, failure: string) {
    setBusy(true);
    setError(null);
    try {
      await job();
    } catch (e) {
      setError(`${failure}: ${message(e)}. Your text is kept.`);
    } finally {
      setBusy(false);
    }
  }

  const take = () => run(() => useEditor.getState().takeFile(path), "Couldn't take the file");

  return (
    <div className={styles.view} role="region" aria-labelledby={headingId}>
      <RecoveryHeader icon={TriangleAlert} headingId={headingId} title={`${name} changed outside the app`}>
        {when ? `Your unsaved draft is from ${when}.` : "Your unsaved edits are in this window."} The file on disk was changed by
        another program or another window. Choose which to keep; nothing is overwritten until you do.
      </RecoveryHeader>
      <div className={styles.actions}>
        <Button variant="primary" disabled={!disk || busy} onClick={() => disk && useEditor.getState().keepMine(path, disk.hash)}>
          Keep mine
        </Button>
        <Button disabled={busy} onClick={() => void take()}>
          Take the file
        </Button>
        <Button disabled={busy} onClick={() => setCopying(true)}>
          Save mine as a copy…
        </Button>
        <span className={styles.hint}>Keep mine reopens your text as unsaved edits on top of the new file.</span>
      </div>
      {readError && (
        <Banner kind="error" action={{ label: "Retry", onClick: () => setReads((n) => n + 1) }}>
          {readError}
        </Banner>
      )}
      {error && (
        <Banner kind="error" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      )}
      <div className={styles.merge}>
        <div className={styles.side}>
          <span className={styles.sideName}>{when ? "Your draft" : "Your text"}</span>
          <span>· unsaved{when ? `, ${when}` : ""}</span>
        </div>
        <div className={styles.side}>
          <span className={styles.sideName}>File on disk</span>
        </div>
        {disk ? (
          <Merge name={name} mine={mine} disk={disk.content} mineLabel={when ? "Your draft" : "Your text"} />
        ) : (
          !readError && <p className={styles.loading}>Reading {name} on disk…</p>
        )}
      </div>
      {copying && (
        <SaveCopyDialog
          title="Save mine as a copy"
          confirmLabel="Save copy"
          path={path}
          defaultName={copyName(path)}
          onClose={() => setCopying(false)}
          onSaved={() => {
            setCopying(false);
            void take();
          }}
        />
      )}
    </div>
  );
}
