import { useEffect, useId, useRef, useState, type DragEvent, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { api, ApiError } from "../../api/client";
import { events } from "../../api/events";
import type { MoveBlock, MoveItem, MovePreview, MoveResult, MoveUnchecked, TreeNode } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { isWithin, nameOf } from "../../stores/editorShared";
import { notify } from "../Notices";
import { ClashDialog, type Answer } from "./AddFiles";
import styles from "./MoveFiles.module.css";
import { Picker } from "./Picker";
import { topItems } from "./useTreeSelection";

type Verb = "move" | "rename";

export const parentOf = (path: string) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
export const join = (dir: string, name: string) => (dir ? `${dir}/${name}` : name);
const placeOf = (folder: string) => (folder ? `${folder}/` : "the project's top folder");
const whatOf = (items: MoveItem[]) => (items.length === 1 ? nameOf(items[0].from) : `${items.length} items`);

/** Whether the name `path` may stand for another item after the move. */
export const renamedBy = (path: string, m: MoveItem) => isWithin(path, m.from) || isWithin(path, m.to);
/** Whether the move touched the item, or something inside it. */
export const overlapsMove = (path: string, m: MoveItem) => renamedBy(path, m) || isWithin(m.from, path) || isWithin(m.to, path);

// ---- What the user is told -----------------------------------------------------------------------

export const tellChanged = (verb: Verb | "delete") => notify({ text: `The files changed. Check the selection and ${verb} again.` });

function blockText({ code, path, only_updates }: MoveBlock, verb: Verb): string {
  const name = nameOf(path ?? "");
  switch (code) {
    case "unsaved":
      return `Save ${name} first, then ${verb}.`;
    case "window_silent":
      return "Another MyLaTeX window isn't responding. Close it or try again.";
    case "agent_change":
      return `Keep or undo the agent's change in ${name} first`;
    case "build":
      return "Wait for the build to finish, or stop it.";
    case "path_too_long":
      return only_updates
        ? `The path of ${name} is too long for its lines to be updated.`
        : `The new path of ${name} would be too long. Use a shorter name or folder.`;
    case "link": // it may lie deep inside a folder that is moved, so its whole path is named
      return `${path} is a link. Links, and folders that hold one, can't be moved or renamed, and nothing can be moved into a link.`;
    case "read_only":
      return `${name} is read-only, so its lines can't be updated.`;
  }
}

/** So many lines are named; the rest are counted. */
const MAX_MENTIONS = 5;

function mentionsText(mentions: MoveUnchecked["mentions"]): string {
  const where = mentions.slice(0, MAX_MENTIONS).map((m) => `${m.path}, line ${m.line}`);
  if (mentions.length > MAX_MENTIONS) where.push(`and ${mentions.length - MAX_MENTIONS} more`);
  return `Also named here, not updated: ${where.join("; ")}.`;
}

function uncheckedTexts(u: MoveUnchecked): string[] {
  return [
    u.macro_paths > 0 && "Paths built by macros can't be checked.",
    u.cloud_only.length > 0 && `Not searched for paths, because they are only in OneDrive: ${u.cloud_only.join(", ")}.`,
    u.unread.length > 0 && `Not searched for paths, because they couldn't be read: ${u.unread.join(", ")}.`,
    u.moved_styles.length > 0 && `Lines that load these moved files aren't checked: ${u.moved_styles.join(", ")}.`,
    u.mentions.length > 0 && mentionsText(u.mentions),
  ].filter((t) => t !== false);
}

/** Says `done` and what the user should know about it; without `always`, only if there is such a thing. A notice that names files stays until closed. */
function tellResult({ kept_aside, unchecked }: MoveResult, done: string, always: boolean, toldBefore: boolean) {
  const texts = toldBefore ? [] : uncheckedTexts(unchecked);
  if (!always && !texts.length && !kept_aside.length) return;
  const namesFiles = !toldBefore && [unchecked.cloud_only, unchecked.unread, unchecked.moved_styles, unchecked.mentions].some((l) => l.length > 0);
  notify({
    text: [done, ...texts].join(" "),
    details: kept_aside.length
      ? kept_aside.map((k) => `The replaced ${k.path} couldn't be put in the Recycle Bin or deleted. It is now ${k.now}.`)
      : undefined,
    persistent: namesFiles || kept_aside.length > 0,
  });
}

/** Keep both gives a file another name, which is said. */
function movedText(moved: MoveItem[], folder: string): string {
  const renamed = moved.filter((m) => nameOf(m.from) !== nameOf(m.to));
  const text = `${whatOf(moved)} moved to ${placeOf(folder)}`;
  if (!renamed.length) return `${text}.`;
  if (moved.length === 1) return `${text} as ${nameOf(moved[0].to)}.`;
  return `${text}. New names: ${renamed.map((m) => `${nameOf(m.from)} is now ${nameOf(m.to)}`).join(", ")}.`;
}

/** Why nothing was moved, with what to do about it. */
function failure(e: unknown, verb: Verb): Error {
  if (!(e instanceof ApiError)) return e instanceof Error ? e : new Error("Something went wrong.");
  const path = (e.detail as { path?: string } | null)?.path;
  const message = e.message.replace(/\.$/, "");
  const nothing = verb === "move" ? "Nothing was moved." : "Nothing was renamed.";
  if (e.code === "not_found" && path) return new Error(`${path} is no longer there. ${nothing}`);
  if (e.code === "file_locked") return new Error(`${message}. Check that no other program has it open and that you may change it, then try again. ${nothing}`);
  if (e.code === "disk_full") return new Error(`Not enough disk space. Free some space, then try again. ${nothing}`);
  if (e.code === "trash_unavailable" && path)
    return new Error(`${nameOf(path)} can't be replaced, because this drive has no Recycle Bin to keep the old file in. ${nothing}`);
  if (e.code === "invalid_request" && e.status === 422) return new Error(`Up to 1000 items can be moved at once. ${nothing}`);
  if (e.code === "file_operation_failed" && !message.endsWith("Nothing was changed")) return new Error(`${message}. ${nothing}`);
  return e;
}

/** The detail of a `move_incomplete` error (backend/studio/errors.py MoveIncomplete). */
interface Incomplete {
  files: { path: string; now: string }[];
  drafts: { path: string; now: string }[];
  tabs: boolean;
}
const incompleteTitle = (verb: Verb) => `The ${verb} couldn't be undone completely`;
/** `now` is the last place the app knows of; the file may not be there. */
const incompleteTexts = (left: Incomplete) => [
  ...left.files.map(({ path, now }) =>
    path === now
      ? `${path} is in its place, but its old text couldn't be restored. The old text is in History.`
      : `${path}: last seen at ${now}.`,
  ),
  ...left.drafts.map(({ path, now }) => `Unsaved work of ${path}: last seen under ${now}.`),
  ...(left.tabs ? ["Some tabs may not open again the next time MyLaTeX starts."] : []),
];

// ---- Dialogs -------------------------------------------------------------------------------------

function Lines({ heading, lines }: { heading: string; lines: { path: string; line: number; text: string; after?: string; reasons?: string[] }[] }) {
  const id = useId();
  return (
    <>
      <p id={id} className={styles.heading}>
        {heading}
      </p>
      <ul className={styles.lines} aria-labelledby={id}>
        {lines.map((l, i) => (
          <li key={i}>
            <span className={styles.where}>
              {l.path}:{l.line}
            </span>
            <code className={styles.code}>{l.text}</code>
            {l.after !== undefined && (
              <code className={styles.code}>
                <span aria-label="becomes" role="img">
                  →
                </span>{" "}
                {l.after}
              </code>
            )}
            {l.reasons?.map((r) => (
              <span key={r} className={styles.reason}>
                {r}
              </span>
            ))}
          </li>
        ))}
      </ul>
    </>
  );
}

type Choice = "update" | "only" | "cancel";

interface PreviewDialogProps {
  title: string;
  verb: Verb;
  preview: MovePreview;
  /** Something changed after an earlier preview, so this one is shown whatever is in it. */
  changed: boolean;
  onAnswer: (choice: Choice) => void;
}

/** What a move would break and change, or why it can't be made. */
function PreviewDialog({ title, verb, preview, changed, onAnswer }: PreviewDialogProps) {
  const cancel = useRef<HTMLButtonElement>(null);
  const stops = preview.blocked.filter((b) => !b.only_updates);
  const blocks = [...new Set((stops.length ? stops : preview.blocked).map((b) => blockText(b, verb)))];
  // Two names on one line are two edits, each with the whole line.
  const lines = [...new Map(preview.edits.map((e) => [`${e.path}:${e.line}`, { ...e, text: e.before }])).values()];
  // Likewise, a line that breaks for two reasons is there twice.
  const byLine = new Map<string, { path: string; line: number; text: string; reasons: string[] }>();
  for (const { reason, ...at } of preview.unfixable) {
    const key = `${at.path}:${at.line}`;
    byLine.set(key, { ...at, reasons: [...(byLine.get(key)?.reasons ?? []), reason] });
  }
  const broken = [...byLine.values()];
  const label = verb === "move" ? "Move" : "Rename";
  return (
    <Dialog
      title={title}
      open
      onClose={() => onAnswer("cancel")}
      initialFocus={cancel}
      footer={
        <>
          {!stops.length && lines.length > 0 && (
            <Button variant="primary" disabled={blocks.length > 0} onClick={() => onAnswer("update")}>
              {label} and update
            </Button>
          )}
          {!stops.length && <Button onClick={() => onAnswer("only")}>{label} only</Button>}
          <Button ref={cancel} onClick={() => onAnswer("cancel")}>
            Cancel
          </Button>
        </>
      }
    >
      {changed && !stops.length && <p className={styles.text}>Something changed since the preview. Check it again.</p>}
      {blocks.length > 0 && (
        <div role="alert" className={styles.blocks}>
          {blocks.map((b) => (
            <p key={b}>{b}</p>
          ))}
        </div>
      )}
      {!stops.length && (
        <>
          {(lines.length > 0 || broken.length > 0) && (
            // In the tab order, so that the arrow keys can scroll it.
            <div className={styles.scroll} role="group" aria-label="Lines that name these files" tabIndex={0}>
              {lines.length > 0 && (
                <Lines heading={lines.length === 1 ? "1 line names these files:" : `${lines.length} lines name these files:`} lines={lines} />
              )}
              {broken.length > 0 && (
                <Lines heading={`${broken.length} ${broken.length === 1 ? "line" : "lines"} will break and can't be updated:`} lines={broken} />
              )}
            </div>
          )}
          {uncheckedTexts(preview.unchecked).map((t) => (
            <p key={t} className={styles.text}>
              {t}
            </p>
          ))}
        </>
      )}
    </Dialog>
  );
}

function IncompleteDialog({ verb, left, onClose }: { verb: Verb; left: Incomplete; onClose: () => void }) {
  return (
    <Dialog title={incompleteTitle(verb)} open onClose={onClose} footer={<Button onClick={onClose}>Close</Button>}>
      <p className={styles.text}>Something went wrong, and not everything could be put back:</p>
      <ul className={`${styles.scroll} ${styles.left}`} tabIndex={0} aria-label="What could not be put back">
        {incompleteTexts(left).map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
    </Dialog>
  );
}

/** Every folder below `node` that isn't one of `paths` or inside one. */
const foldersOf = (node: TreeNode, paths: string[]): string[] =>
  (node.children ?? []).flatMap((c) => (c.kind === "dir" && !paths.some((p) => isWithin(c.path, p)) ? [c.path, ...foldersOf(c, paths)] : []));

/** "Move to…": every folder of the project that `paths` can go to, the top folder ("") first; not one they are all in already. */
export function MoveToPicker({ root, paths, onPick, onClose }: { root: TreeNode; paths: string[]; onPick: (folder: string) => void; onClose: () => void }) {
  const folders = [{ id: "", label: "The project's top folder" }, ...foldersOf(root, paths).map((f) => ({ id: f, label: `${f}/` }))];
  return (
    <Picker
      title="Move to…"
      placeholder="Folder name, for example figures…"
      emptyText="No folder matches."
      items={folders.filter((f) => paths.some((p) => parentOf(p) !== f.id))}
      onPick={onPick}
      onClose={onClose}
    />
  );
}

// ---- Moving --------------------------------------------------------------------------------------

/** A click so soon after a dialog appears is the second half of a double click on the one before. */
const DOUBLE_CLICK_MS = 500;

/** Holds one dialog, and keeps its buttons from a click or a held key that was meant for the dialog before it. */
export function Question({ children }: { children: ReactNode }) {
  const ready = useRef(false);
  useEffect(() => {
    const timer = setTimeout(() => (ready.current = true), DOUBLE_CLICK_MS);
    return () => clearTimeout(timer);
  }, []);
  const stop = (e: MouseEvent | KeyboardEvent) => {
    e.preventDefault();
    e.stopPropagation();
  };
  return (
    <div
      className={styles.question}
      // A click made with the keyboard has detail 0.
      onClickCapture={(e) => !ready.current && e.detail > 0 && (e.target as HTMLElement).closest("button") && stop(e)}
      onKeyDownCapture={(e) => e.repeat && (e.key === "Enter" || e.key === " ") && stop(e)}
    >
      {children}
    </div>
  );
}

/** The move was called off because other moves touched its files. */
class FilesChanged extends Error {}

const listClosed = () => new Error("The file list was closed before the move was made. Nothing was moved.");

/** A move from its start to its end, as the news of other moves sees it. */
interface Running {
  items: MoveItem[];
  /** Another move touched an item or the target folder. */
  changed: boolean;
  /** The moves told of since the request was sent (its own is among them, or comes later); null before. */
  sent: string[] | null;
  /** Closes the open dialog and ends the move with that error. */
  stop: ((why: Error) => void) | null;
}
const keyOf = (moves: MoveItem[]) => JSON.stringify(moves.map((m) => [m.from, m.to]));

/** What the move answers when the preview it was based on no longer holds. */
const OUTDATED = ["move_changed", "move_blocked", "conflict", "target_exists"];

/**
 * Moves and renames files: a preview, the user's answers if there is anything to ask, then the move. Both resolve to what
 * moved (nothing if the user cancelled; null if another move touched the files first, which the user has been told) and
 * reject with a message for the user. `dialog` must be rendered by the caller.
 * Open tabs and the selection follow through the `files.moved` event.
 */
export function useMoveFiles(projectId: string, reload: () => Promise<void>) {
  const [dialog, setDialog] = useState<ReactNode>(null);
  const [busy, setBusy] = useState(false);
  const running = useRef<Running | null>(null);
  /** The last move made here, if its event has not come yet. */
  const own = useRef<string | null>(null);
  const asked = useRef(0);
  const shown = useRef(true);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
      running.current?.stop?.(listClosed()); // its dialog goes too
    };
  }, []);

  function heard(moves: MoveItem[]) {
    const key = keyOf(moves);
    if (own.current === key) {
      own.current = null;
      return;
    }
    const now = running.current;
    if (!now) return;
    now.sent?.push(key);
    const touched = (i: MoveItem) => moves.some((m) => overlapsMove(i.from, m) || renamedBy(parentOf(i.to), m));
    if (!now.items.some(touched)) return;
    now.changed = true;
    if (!now.sent) now.stop?.(new FilesChanged());
  }
  // A move that is under way listens for itself (see `start`), even when the tree is no longer shown.
  useEffect(() => events.subscribe("files.moved", (e) => e.project_id === projectId && !running.current && heard(e.moves)));

  const show = (content: ReactNode) => setDialog(<Question key={++asked.current}>{content}</Question>);

  function ask<T>(question: (answer: (a: T) => void) => ReactNode): Promise<T> {
    if (!shown.current) throw listClosed();
    return new Promise((resolve, reject) => {
      const now = running.current!;
      const close = () => {
        setDialog(null);
        now.stop = null;
      };
      now.stop = (why) => {
        close();
        reject(why);
      };
      show(
        question((a) => {
          close();
          resolve(a);
        }),
      );
    });
  }

  async function run(verb: Verb, now: Running, titleOf: (items: MoveItem[]) => string, done: (moved: MoveItem[]) => string): Promise<MoveItem[]> {
    const { items } = now;
    const url = `/projects/${projectId}/files/move`;
    const names = items.map((i) => nameOf(i.from).toLowerCase());
    const onClash: Record<string, Answer> = {};
    let all: Answer | null = null;
    let changed = false;

    const replacing = () => Object.keys(onClash).filter((from) => onClash[from] === "replace");
    const replaceRefused = (e: unknown) => e instanceof ApiError && e.code === "invalid_request" && e.status === 400 && replacing().length > 0;
    /** From here on nothing is sent without a new answer, and no file is replaced that the user chose to replace as it was before. */
    function startOver() {
      changed = true;
      all = null;
      for (const from of replacing()) delete onClash[from];
    }

    for (;;) {
      let preview: MovePreview;
      try {
        preview = await api.post<MovePreview>(`${url}/preview`, { items, on_clash: onClash });
      } catch (e) {
        if (!replaceRefused(e)) throw e;
        startOver();
        continue;
      } finally {
        if (now.changed) throw new FilesChanged();
      }
      if (preview.blocked.some((b) => !b.only_updates)) {
        await ask<Choice>((answer) => <PreviewDialog title={titleOf(items)} verb={verb} preview={preview} changed={changed} onAnswer={answer} />);
        return [];
      }
      if (preview.clashes.length) {
        if (verb === "rename") throw new Error(["Target already exists", preview.clashes[0].why_not].filter(Boolean).join(". "));
        for (const c of preview.clashes) {
          let choice: Answer | null = all === "replace" && !c.can_replace ? null : all;
          if (choice === null || c.from in onClash) {
            const name = nameOf(c.from).toLowerCase();
            const said = await ask<{ choice: Answer; all: boolean } | null>((answer) => (
              <ClashDialog
                name={nameOf(c.to)}
                item={names.filter((n) => n === name).length > 1 ? c.from : undefined}
                canReplace={c.can_replace}
                whyNot={c.why_not}
                onAnswer={(a, forAll) => answer({ choice: a, all: forAll })}
                onCancel={() => answer(null)}
              />
            ));
            if (!said) return [];
            choice = said.choice;
            if (said.all) all = choice;
          }
          onClash[c.from] = choice;
        }
        continue;
      }
      if (!preview.items.length) {
        if (Object.keys(onClash).length) notify({ text: "Nothing was moved." });
        return [];
      }
      const needsAnswer = changed || preview.edits.length > 0 || preview.unfixable.length > 0 || preview.blocked.length > 0;
      const choice = needsAnswer
        ? await ask<Choice>((answer) => (
            <PreviewDialog title={titleOf(preview.items)} verb={verb} preview={preview} changed={changed} onAnswer={answer} />
          ))
        : "only";
      if (choice === "cancel") return [];
      if (now.changed) throw new FilesChanged();
      now.sent = [];
      try {
        const result = await api.post<MoveResult>(url, { items, on_clash: onClash, update_paths: choice === "update", token: preview.token });
        const key = keyOf(result.moves);
        if (result.moves.length && !now.sent.includes(key)) own.current = key;
        tellResult(result, done(result.moves), verb === "move", needsAnswer);
        return result.moves;
      } catch (e) {
        if (!(e instanceof ApiError && OUTDATED.includes(e.code)) && !replaceRefused(e)) throw e;
        if (now.changed) throw new FilesChanged();
        now.sent = null;
        startOver();
      }
    }
  }

  async function start(
    verb: Verb,
    items: MoveItem[],
    ...texts: [titleOf: (items: MoveItem[]) => string, done: (moved: MoveItem[]) => string]
  ): Promise<MoveItem[] | null> {
    if (running.current) throw new Error("Another move is still running. Try again when it is done.");
    const now: Running = { items, changed: false, sent: null, stop: null };
    running.current = now;
    setBusy(true);
    const off = events.subscribe("files.moved", (e) => e.project_id === projectId && heard(e.moves));
    try {
      const moved = await run(verb, now, ...texts);
      if (moved.length) await reload();
      return moved;
    } catch (e) {
      if (e instanceof FilesChanged) {
        tellChanged(verb);
        return null;
      }
      void reload(); // what the tree shows may be why it failed
      if (e instanceof ApiError && e.code === "move_incomplete") {
        const left = e.detail as Incomplete;
        if (shown.current) show(<IncompleteDialog verb={verb} left={left} onClose={() => setDialog(null)} />);
        else notify({ text: incompleteTitle(verb), details: incompleteTexts(left), persistent: true });
        return [];
      }
      const why = failure(e, verb);
      if (shown.current) throw why;
      notify({ text: why.message, persistent: true });
      return [];
    } finally {
      off();
      running.current = null;
      setBusy(false);
    }
  }

  return {
    move: (paths: string[], folder: string) =>
      start(
        "move",
        paths.map((from) => ({ from, to: join(folder, nameOf(from)) })),
        (items) => `Move ${whatOf(items)} to ${placeOf(folder)}`,
        (moved) => movedText(moved, folder),
      ),
    rename: (path: string, to: string) =>
      start(
        "rename",
        [{ from: path, to }],
        () => `Rename ${nameOf(path)}`,
        () => `${nameOf(path)} renamed to ${nameOf(to)}.`,
      ),
    busy,
    dialog,
  };
}

// ---- Dragging ------------------------------------------------------------------------------------

/** The type of a drag of tree items; its data is JSON {project_id, paths}. Files from Explorer never have it. */
export const MOVE_TYPE = "application/x-mylatex-paths";
/** Resting this long on a closed folder opens it. */
const OPEN_AFTER_MS = 800;

/** The drag that began in this page: the browser hides a drag's data until the drop. `moved`: one of its items has moved since. */
let dragged: { projectId: string; paths: string[]; moved: boolean } | null = null;

events.subscribe("files.moved", (e) => {
  if (dragged?.projectId === e.project_id && dragged.paths.some((p) => e.moves.some((m) => renamedBy(p, m)))) dragged.moved = true;
});

/** A drop's data can come from any page, so nothing about it is taken for granted. */
function readDrag(data: string): { project_id: unknown; paths: string[] } | null {
  try {
    const d = JSON.parse(data) as { project_id?: unknown; paths?: unknown } | null;
    if (!Array.isArray(d?.paths) || !d.paths.every((p): p is string => typeof p === "string" && p !== "")) return null;
    return { project_id: d.project_id, paths: d.paths };
  } catch {
    return null;
  }
}

interface TreeDragOptions {
  projectId: string;
  /** The item whose row holds an element; undefined for the tree's empty area. */
  nodeAt: (target: EventTarget) => TreeNode | undefined;
  isOpen: (folder: string) => boolean;
  openFolder: (folder: string) => void;
  /** `moved`: the paths may stand for other items by now. */
  onMove: (paths: string[], folder: string, moved: boolean) => void;
  /** Files dropped from Explorer. */
  onFiles: (e: DragEvent, folder: string) => void;
}

/** Drags over the tree: its own items move, files from Explorer are copied. */
export function useTreeDrag({ projectId, nodeAt, isOpen, openFolder, onMove, onFiles }: TreeDragOptions) {
  const [target, setTarget] = useState<{ folder: string; move: boolean } | null>(null);
  const rest = useRef<{ folder: string; timer: ReturnType<typeof setTimeout> } | null>(null);
  useEffect(() => () => clearTimeout(rest.current?.timer), []);

  function restOn(folder: string | null) {
    if ((rest.current?.folder ?? null) === folder) return;
    clearTimeout(rest.current?.timer);
    rest.current = folder === null ? null : { folder, timer: setTimeout(() => openFolder(folder), OPEN_AFTER_MS) };
  }
  function show(next: typeof target) {
    setTarget((t) => (t?.folder === next?.folder && t?.move === next?.move ? t : next)); // it is called many times a second
  }
  function clear() {
    restOn(null);
    show(null);
  }

  const kindOf = (e: DragEvent) => {
    const types = Array.from(e.dataTransfer.types ?? []);
    return types.includes(MOVE_TYPE) ? "move" : types.includes("Files") ? "copy" : null;
  };
  const folderOf = (node: TreeNode | undefined) => (!node ? "" : node.kind === "dir" ? node.path : parentOf(node.path));

  return {
    /** The folder a drop now would go to. */
    folder: target?.folder ?? null,
    label: target && (
      <p className={styles.dropLabel} aria-hidden="true">
        {target.move ? "Move" : "Copy"} to {placeOf(target.folder)}
      </p>
    ),
    /** For a row that can be dragged; `take` says which paths go along. */
    rowProps: (take: () => string[]) => ({
      draggable: true,
      onDragStart: (e: DragEvent) => {
        const paths = take();
        dragged = { projectId, paths, moved: false };
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData(MOVE_TYPE, JSON.stringify({ project_id: projectId, paths }));
      },
      onDragEnd: () => {
        dragged = null;
        clear();
      },
    }),
    listProps: {
      onDragOver: (e: DragEvent) => {
        const kind = kindOf(e);
        if (!kind) return;
        const node = nodeAt(e.target);
        const folder = folderOf(node);
        const paths = kind === "move" ? (dragged?.paths ?? []) : [];
        const inItself = paths.some((p) => isWithin(folder, p));
        restOn(node?.kind === "dir" && !isOpen(folder) && !inItself ? folder : null);
        const already = paths.length > 0 && paths.every((p) => parentOf(p) === folder);
        if (kind === "move" && (node?.kind === "link" || inItself || already)) return show(null);
        e.preventDefault(); // allows the drop
        e.dataTransfer.dropEffect = kind;
        show({ folder, move: kind === "move" });
      },
      onDragLeave: (e: DragEvent) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) clear();
      },
      onDrop: (e: DragEvent) => {
        const kind = kindOf(e);
        if (!kind) return;
        e.preventDefault();
        clear();
        const node = nodeAt(e.target);
        const folder = folderOf(node);
        if (kind === "copy") return onFiles(e, folder);
        const moved = dragged?.moved ?? false;
        dragged = null;
        const data = readDrag(e.dataTransfer.getData(MOVE_TYPE));
        if (!data || node?.kind === "link") return;
        if (data.project_id !== projectId) return notify({ text: "Files can only be moved within their own project." });
        const paths = topItems(data.paths).filter((p) => parentOf(p) !== folder);
        if (paths.length && !paths.some((p) => isWithin(folder, p))) onMove(paths, folder, moved);
      },
    },
  };
}
