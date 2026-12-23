import { useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../../api/client";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { CLOUD_UNAVAILABLE } from "../../stores/editorShared";
import { notify } from "../Notices";
import { formatBytes } from "../projects/format";
import styles from "./AddFiles.module.css";

export type Answer = "replace" | "keep_both" | "skip";
interface Upload {
  path: string;
  outcome: "written" | "replaced" | "skipped";
}

const join = (dir: string, name: string) => (dir ? `${dir}/${name}` : name);
const url = (projectId: string, path: string, onClash: string) =>
  `/projects/${projectId}/upload?path=${encodeURIComponent(path)}&on_clash=${onClash}`;

/** Why a file failed, with what to do about it. */
function failure(name: string, e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "file_too_large") {
      const limit = (e.detail as { limit_bytes?: number } | null)?.limit_bytes;
      return `${name}: too large${limit ? ` (the limit is ${formatBytes(limit)})` : ""}.`;
    }
    if (e.code === "disk_full") return `${name}: not enough disk space. Free some space, then add it again.`;
    if (e.code === "path_too_long") return `${name}: the path is too long. Use a shorter name or folder.`;
    if (e.code === "cloud_file_unavailable") return `${name}: ${CLOUD_UNAVAILABLE}.`;
    return `${name}: ${e.message.replace(/\.$/, "")}. Try adding it again.`;
  }
  return `${name}: something went wrong. Try adding it again.`;
}

function summary(added: number, replaced: number, skipped: number, failed: number): string {
  return [added && `${added} added`, replaced && `${replaced} replaced`, skipped && `${skipped} skipped`, failed && `${failed} failed`]
    .filter(Boolean)
    .join(", ");
}

interface ClashDialogProps {
  name: string;
  onAnswer: (a: Answer, all: boolean) => void;
  canReplace?: boolean;
  /** Why not, as a sentence. */
  whyNot?: string | null;
  /** The old path of the item this is about, where its name alone doesn't say. */
  item?: string;
  /** Calls off everything, by its own button, Close and Esc; without it those two skip this file. */
  onCancel?: () => void;
}

export function ClashDialog({ name, onAnswer, canReplace = true, whyNot, item, onCancel }: ClashDialogProps) {
  const [all, setAll] = useState(false);
  const skip = useRef<HTMLButtonElement>(null);
  return (
    <Dialog
      title={`${name} already exists`}
      open
      onClose={onCancel ?? (() => onAnswer("skip", false))}
      initialFocus={skip}
      footer={
        <>
          {canReplace && <Button onClick={() => onAnswer("replace", all)}>Replace</Button>}
          <Button onClick={() => onAnswer("keep_both", all)}>Keep both</Button>
          <Button ref={skip} onClick={() => onAnswer("skip", all)}>
            Skip
          </Button>
          {onCancel && <Button onClick={onCancel}>Cancel</Button>}
        </>
      }
    >
      {item && <p className={styles.text}>Item being moved: {item}</p>}
      <p className={styles.text}>
        {canReplace
          ? "Replace puts the old file in the file's history if it is a text file, otherwise in the Recycle Bin."
          : `Replace isn't available. ${whyNot ?? ""}`}{" "}
        Keep both adds the new one under another name. Skip leaves the old {canReplace ? "file" : "one"} alone.
      </p>
      <label className={styles.tick}>
        <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
        <span>Apply to all remaining clashes</span>
      </label>
    </Dialog>
  );
}

/**
 * Uploads files into a project folder, one request at a time so the questions come in a fixed order.
 * `dialog` must be rendered by the caller. The tree and open tabs follow through the backend's file events;
 * `reload` just makes the tree current once the batch is done.
 */
export function useAddFiles(projectId: string, reload: () => Promise<void>) {
  const [clash, setClash] = useState<{ name: string; answer: (a: Answer, all: boolean) => void } | null>(null);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const queue = useRef<{ files: File[]; folder: string }[]>([]);

  const ask = (name: string) =>
    new Promise<{ answer: Answer; all: boolean }>((resolve) =>
      setClash({
        name,
        answer: (answer, all) => {
          setClash(null);
          resolve({ answer, all });
        },
      }),
    );

  async function runBatch(files: File[], folder: string) {
    const count = { written: 0, replaced: 0, skipped: 0 };
    const failures: string[] = [];
    let remembered: Answer | null = null;
    for (const file of files) {
      const path = join(folder, file.name);
      try {
        let res: Upload;
        if (remembered) {
          res = remembered === "skip" ? { path, outcome: "skipped" } : await api.putFile<Upload>(url(projectId, path, remembered), file);
        } else {
          try {
            res = await api.putFile<Upload>(url(projectId, path, "ask"), file);
          } catch (e) {
            if (!(e instanceof ApiError && e.code === "target_exists")) throw e;
            const { answer, all } = await ask(file.name);
            if (all) remembered = answer;
            res = answer === "skip" ? { path, outcome: "skipped" } : await api.putFile<Upload>(url(projectId, path, answer), file);
          }
        }
        count[res.outcome]++;
      } catch (e) {
        failures.push(failure(file.name, e));
      }
    }
    const text = summary(count.written, count.replaced, count.skipped, failures.length);
    // A batch with failures stays on screen until it is closed; a clean one fades.
    if (text) notify(failures.length ? { text, details: failures, persistent: true } : { text });
    await reload();
  }

  /** Drops that arrive while a batch runs wait their turn, each with its own summary. */
  async function addFiles(files: File[], folder: string) {
    if (files.length === 0) return;
    queue.current.push({ files, folder });
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      for (let next = queue.current.shift(); next; next = queue.current.shift()) await runBatch(next.files, next.folder);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  const dialog: ReactNode = clash && <ClashDialog key={clash.name} name={clash.name} onAnswer={clash.answer} />;
  return { addFiles, busy, dialog };
}
