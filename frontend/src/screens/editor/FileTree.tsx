import {
  BookOpen,
  Check,
  CircleAlert,
  ChevronDown,
  ChevronRight,
  File,
  FileCode,
  FilePlus,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Image,
  Star,
  Upload,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type DragEvent, type KeyboardEvent, type MouseEvent } from "react";
import { api, ApiError } from "../../api/client";
import { events } from "../../api/events";
import type { DependenciesOut, MoveItem, ProjectOut, TreeNode, TreeOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Menu, type MenuItem } from "../../components/Menu";
import { useProjects } from "../../stores/projects";
import { notify } from "../Notices";
import { useAddFiles } from "./AddFiles";
import styles from "./FileTree.module.css";
import { join, MoveToPicker, overlapsMove, parentOf, renamedBy, tellChanged, useMoveFiles, useTreeDrag } from "./MoveFiles";
import { topItems, useTreeSelection } from "./useTreeSelection";

interface FileTreeProps {
  project: ProjectOut;
  tree: TreeOut | null;
  loadFailed: boolean;
  reload: () => Promise<void>;
  /** Project-relative paths of files with unsaved edits. */
  unsavedPaths: ReadonlySet<string>;
  onOpenFile: (path: string) => void;
}

type Row = { node: TreeNode; depth: number } | { adding: "file" | "folder"; parent: string; depth: number };

const LEFTOVER_TIP =
  "A leftover from a build or another editor. MyLaTeX never deletes it automatically.";
const UNUSED_TIP = "No main file uses this file";
const IMAGE = /\.(png|jpe?g|gif|webp|svg|pdf|eps)$/i;

function iconFor(node: TreeNode, open: boolean): LucideIcon {
  if (node.kind === "dir") return open ? FolderOpen : Folder;
  const n = node.name.toLowerCase();
  if (n.endsWith(".tex")) return FileText;
  if (n.endsWith(".bib")) return BookOpen;
  if (n.endsWith(".cls") || n.endsWith(".sty")) return FileCode;
  if (IMAGE.test(n)) return Image;
  return File;
}

const clock = (iso: string | null) => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime()) ? `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}` : null;
};

/** The tooltip of an unused mark: the newest build time per main file, and which main files are only estimated. */
function unusedTip(deps: DependenciesOut, folder: boolean): string {
  const latest = new Map<string, { iso: string; time: string }>();
  for (const b of deps.last_builds) {
    const time = clock(b.finished_at);
    const known = latest.get(b.root);
    if (time && b.finished_at && (!known || b.finished_at > known.iso)) latest.set(b.root, { iso: b.finished_at, time });
  }
  const parts: string[] = [];
  if (latest.size) parts.push(`last builds: ${[...latest].map(([root, v]) => `${root} ${v.time}`).join(", ")}`);
  if (deps.estimated_for.length) parts.push(`estimated: ${deps.estimated_for.map((r) => `${r} has not been built yet`).join(", ")}`);
  const head = folder ? "No main file uses any file in this folder" : UNUSED_TIP;
  return parts.length ? `${head} (${parts.join("; ")})` : head;
}

/** Paths of the files below a folder. */
function filesBelow(node: TreeNode): string[] {
  return (node.children ?? []).flatMap((c) => (c.kind === "dir" ? filesBelow(c) : c.kind === "file" ? [c.path] : []));
}

/** Every item below a folder, folders and links included. */
const itemsBelow = (node: TreeNode): TreeNode[] => (node.children ?? []).flatMap((c) => [c, ...itemsBelow(c)]);

const messageOf = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.");

export function FileTree({ project, tree, loadFailed, reload, unsavedPaths, onOpenFile }: FileTreeProps) {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const [adding, setAdding] = useState<{ kind: "file" | "folder"; parent: string } | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  /** A move touched the item whose name is being typed. */
  const [renameLost, setRenameLost] = useState(false);
  /** Set while a typed name is being sent: `rename` then deals with other moves itself. `touched`: a move touched the item. */
  const nameSent = useRef<{ touched: boolean } | null>(null);
  /** What the Delete dialog asks about; `moved` once a move has touched any of it. */
  const [deleting, setDeleting] = useState<{ nodes: TreeNode[]; moved: boolean } | null>(null);
  /** What the "Move to…" list is open for, likewise. */
  const [moving, setMoving] = useState<typeof deleting>(null);
  /** Where items have just arrived, to be selected and focused once their rows are there. */
  const [arrived, setArrived] = useState<string[] | null>(null);
  /** The moves told of since the tree was last read, and the reading under way: until it is in, a row may stand for another file. */
  const told = useRef<{ moves: MoveItem[]; read: Promise<void> } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const add = useAddFiles(project.id, reload);
  const moves = useMoveFiles(project.id, reload);
  const [deps, setDeps] = useState<DependenciesOut | null>(null);
  const [hideUnused, setHideUnused] = useState(false);

  // Which files no main file uses: read again when the tree changes, a build finishes or the main files change.
  const mainFilesKey = project.main_files.map((m) => `${m.id}:${m.rel_path}:${m.profiles.map((p) => p.id).join(",")}`).join(";");
  useEffect(() => {
    setDeps(null);
  }, [project.id]);
  useEffect(() => {
    let current = true;
    let request = 0;
    const load = () => {
      const mine = ++request;
      api
        .get<DependenciesOut>(`/projects/${project.id}/analysis/dependencies`)
        .then((d) => current && mine === request && setDeps(d))
        .catch(() => current && mine === request && setDeps(null));
    };
    load();
    const off = events.subscribe("build.finished", (e) => e.project_id === project.id && load());
    return () => {
      current = false;
      off();
    };
  }, [project.id, project.default_root, mainFilesKey, tree]);

  const unusedFiles = new Set(deps?.unused ?? []);
  const isUnused = (node: TreeNode) => {
    if (node.kind === "file") return unusedFiles.has(node.path);
    if (node.kind !== "dir") return false;
    const files = filesBelow(node);
    return files.length > 0 && files.every((p) => unusedFiles.has(p));
  };

  const rows: Row[] = [];
  if (adding?.parent === "") rows.push({ adding: adding.kind, parent: "", depth: 0 });
  const walk = (nodes: TreeNode[], depth: number) => {
    for (const node of nodes) {
      if (hideUnused && isUnused(node)) continue;
      rows.push({ node, depth });
      if (node.kind !== "dir" || !open.has(node.path)) continue;
      if (adding?.parent === node.path) rows.push({ adding: adding.kind, parent: node.path, depth: depth + 1 });
      walk(node.children ?? [], depth + 1);
    }
  };
  walk(tree?.root.children ?? [], 0);

  const nodeRows = rows.filter((r): r is { node: TreeNode; depth: number } => "node" in r);
  const sel = useTreeSelection(nodeRows.map((r) => r.node.path));
  const several = sel.selected.size > 1;
  const top = new Set(topItems(sel.selected));
  const tabbable = sel.focused ?? [...sel.selected][0] ?? nodeRows[0]?.node.path;

  // Subscribed anew after each render: following a move takes the rows as they are now.
  useLayoutEffect(() =>
    events.subscribe("files.moved", (e) => {
      if (e.project_id !== project.id) return;
      e.moves.forEach((m) => sel.rename(m.from, m.to));
      const touched = (by: typeof overlapsMove) => (n: TreeNode) => e.moves.some((m) => by(n.path, m));
      setDeleting((d) => d && { ...d, moved: d.moved || d.nodes.some(touched(overlapsMove)) });
      setMoving((d) => d && { ...d, moved: d.moved || d.nodes.some(touched(renamedBy)) });
      if (renaming !== null && e.moves.some((m) => renamedBy(renaming, m))) {
        if (nameSent.current) nameSent.current.touched = true;
        else setRenameLost(true);
      }
      told.current = { moves: [...(told.current?.moves ?? []), ...e.moves], read: reload() };
    }),
  );
  useLayoutEffect(() => {
    told.current = null;
  }, [tree]);

  /** Waits until the tree is as the last move left it. False if a move told of meanwhile touched any of `paths`. */
  async function stillThere(paths: string[], touches: (path: string, m: MoveItem) => boolean): Promise<boolean> {
    let there = true;
    let seen: typeof told.current = null;
    while (told.current && told.current !== seen) {
      seen = told.current;
      await seen.read;
      there &&= !paths.some((p) => seen!.moves.some((m) => touches(p, m)));
    }
    return there;
  }

  // The Delete dialog and the "Move to…" list close when what they are for changes. The tree alone can't tell: another file may have taken a name.
  useEffect(() => {
    if (!deleting && !moving) return;
    const kinds = new Map(tree && itemsBelow(tree.root).map((n) => [n.path, n.kind]));
    const changed = (d: typeof deleting) => d !== null && (d.moved || d.nodes.some((n) => kinds.get(n.path) !== n.kind));
    if (changed(deleting)) {
      setDeleting(null);
      tellChanged("delete");
    }
    if (changed(moving)) {
      setMoving(null);
      tellChanged("move");
    }
  }, [deleting, moving, tree]);

  useEffect(() => {
    if (!renameLost) return;
    setRenameLost(false);
    setRenaming(null);
    tellChanged("rename");
  }, [renameLost]);

  // Moved items are selected at their new place, and the first gets the focus, unless the user is busy elsewhere by now.
  useEffect(() => {
    if (!arrived) return;
    setArrived(null);
    if (renaming !== null) return;
    const shown = nodeRows.map((r) => r.node.path).filter((p) => arrived.includes(p));
    if (!shown.length) shown.push(parentOf(arrived[0])); // hidden: its folder
    if (!nodeRows.some((r) => r.node.path === shown[0])) return;
    sel.one(shown[0]);
    shown.slice(1).forEach((p) => sel.pick(p, { ctrl: true }));
    const at = document.activeElement;
    if (at === null || at === document.body || list.current?.contains(at)) focusRow(shown[0], sel.focus);
    else sel.focus(shown[0]);
  }, [arrived]); // eslint-disable-line react-hooks/exhaustive-deps

  async function attempt(work: Promise<unknown>) {
    setError(null);
    try {
      await work;
      return true;
    } catch (e) {
      setError(messageOf(e));
      return false;
    }
  }

  function toggle(path: string, on?: boolean) {
    setOpen((s) => {
      const next = new Set(s);
      if (on ?? !next.has(path)) next.add(path);
      else next.delete(path);
      return next;
    });
  }

  function focusRow(path: string | undefined, select: (path: string) => void = sel.one) {
    const row = path !== undefined && list.current?.querySelector<HTMLElement>(`[data-path="${CSS.escape(path)}"]`);
    if (!row) return;
    select(path);
    row.focus();
  }

  /** Up and Down: Shift extends the selection, Ctrl moves only the focus. */
  function step(e: KeyboardEvent, from: number, delta: 1 | -1) {
    const path = nodeRows[Math.max(0, Math.min(nodeRows.length - 1, from + delta))]?.node.path;
    if (e.shiftKey) focusRow(path, () => sel.extend(delta));
    else if (e.ctrlKey) focusRow(path, () => sel.moveFocus(delta));
    else focusRow(path);
  }

  /** A command on a row is for the whole selection when the row is in it; otherwise the row is selected first. */
  function selectFor(path: string) {
    if (!sel.selected.has(path)) sel.one(path);
  }
  const forSeveral = (path: string) => several && sel.selected.has(path);

  /** What a command on a row is for. */
  function chosen(node: TreeNode): TreeNode[] {
    selectFor(node.path);
    return forSeveral(node.path) ? nodeRows.flatMap((r) => (top.has(r.node.path) ? r.node : [])) : [node];
  }

  async function askDelete(node: TreeNode) {
    const nodes = chosen(node);
    setDeleting({ nodes, moved: !(await stillThere(nodes.map((n) => n.path), overlapsMove)) });
  }

  async function askMove(node: TreeNode) {
    const nodes = chosen(node);
    setMoving({ nodes, moved: !(await stillThere(nodes.map((n) => n.path), renamedBy)) });
  }

  async function askName(node: TreeNode) {
    selectFor(node.path);
    if (await stillThere([node.path], renamedBy)) setRenaming(node.path);
    else tellChanged("rename");
  }

  async function moveTo(paths: string[], folder: string) {
    if (!(await stillThere([...paths, folder], renamedBy))) return tellChanged("move");
    let moved: MoveItem[] = [];
    await attempt(moves.move(paths, folder).then((m) => (moved = m ?? [])));
    arrive(moved.map((m) => m.to));
  }

  function arrive(paths: string[]) {
    if (!paths.length) return;
    for (const p of paths) for (let dir = parentOf(p); dir; dir = parentOf(dir)) toggle(dir, true);
    setArrived(paths);
  }

  function startAdding(kind: "file" | "folder") {
    const parent = selectedFolder();
    if (parent) toggle(parent, true);
    setError(null);
    setAdding({ kind, parent });
  }

  /** Where new and added files go: the selected folder (or the folder of the selected file), else the project root. With several selected, or none, the row in focus counts. */
  function selectedFolder() {
    const path = several ? sel.focused : ([...sel.selected][0] ?? sel.focused);
    const node = nodeRows.find((r) => r.node.path === path)?.node;
    return !node ? "" : node.kind === "dir" ? node.path : parentOf(node.path);
  }

  const drag = useTreeDrag({
    projectId: project.id,
    nodeAt: (target) => {
      const path = (target as HTMLElement).closest<HTMLElement>("[data-path]")?.dataset.path;
      return nodeRows.find((r) => r.node.path === path)?.node;
    },
    isOpen: (folder) => open.has(folder),
    openFolder: (folder) => toggle(folder, true),
    onMove: (paths, folder, moved) => (moved ? tellChanged("move") : void moveTo(paths, folder)),
    onFiles: addDropped,
  });

  function addDropped(e: DragEvent, folder: string) {
    // A dropped folder shows up as a "file" that cannot be read, so it is left out.
    const items = Array.from(e.dataTransfer.items ?? []).filter((i) => i.kind === "file");
    const files = items.length
      ? items.filter((i) => !i.webkitGetAsEntry?.()?.isDirectory).flatMap((i) => i.getAsFile() ?? [])
      : Array.from(e.dataTransfer.files);
    if (items.length > files.length) notify({ text: "Folders can't be added yet. Add the files inside them instead." });
    void add.addFiles(files, folder);
  }

  async function create(name: string) {
    if (!adding) return;
    const trimmed = name.trim();
    if (!trimmed) return setAdding(null);
    const ok = await attempt(api.post(`/projects/${project.id}/file/create`, { path: join(adding.parent, trimmed), kind: adding.kind }));
    if (!ok) return;
    setAdding(null);
    await reload();
  }

  async function rename(node: TreeNode, name: string) {
    const trimmed = name.trim();
    if (!trimmed || trimmed === node.name) return setRenaming(null);
    if (nameSent.current || moves.busy) return; // Enter pressed twice
    const sent = (nameSent.current = { touched: false });
    try {
      if (!(await stillThere([node.path], renamedBy))) {
        setRenaming(null);
        return tellChanged("rename");
      }
      let moved: MoveItem[] | null = [];
      const ok = await attempt(moves.rename(node.path, join(parentOf(node.path), trimmed)).then((m) => (moved = m)));
      // A refused name can still be changed in its field, unless the row may stand for another file by now.
      if (ok || sent.touched) setRenaming(null);
      if (!ok && sent.touched) return;
      // A dialog took the focus from the name field, which is gone.
      if (moved) arrive([(moved as MoveItem[])[0]?.to ?? node.path]);
    } finally {
      nameSent.current = null;
    }
  }

  async function trash(nodes: TreeNode[]) {
    setDeleting(null);
    await attempt(api.post(`/projects/${project.id}/file/trash`, { paths: nodes.map((n) => n.path) }));
    await reload(); // after a failure too: some of the items may have gone
  }

  function menuItems(node: TreeNode): MenuItem[] {
    const isFile = node.kind === "file";
    const disabled = forSeveral(node.path);
    const absolute = (path: string) => `${project.path}\\${path.replaceAll("/", "\\")}`;
    return [
      { label: "Open", disabled, onSelect: () => (isFile ? onOpenFile(node.path) : toggle(node.path)) },
      ...(isFile && node.name.toLowerCase().endsWith(".tex")
        ? [
            {
              label: "Set as main file",
              disabled,
              onSelect: () => void attempt(useProjects.getState().patchProject(project.id, { default_root: node.path })),
            },
          ]
        : []),
      { label: "Rename", kbd: "F2", disabled, onSelect: () => void askName(node) },
      { label: "Move to…", disabled: moves.busy || (node.kind === "link" && !disabled), onSelect: () => void askMove(node) },
      { label: "Delete", kbd: "Del", danger: true, onSelect: () => void askDelete(node) },
      "separator",
      {
        label: "Copy path",
        onSelect: () => void attempt(navigator.clipboard.writeText((disabled ? [...top] : [node.path]).map(absolute).join("\n"))),
      },
      // The backend reveals the project folder; there is no route that selects a single file.
      { label: "Show in Explorer", disabled, onSelect: () => void attempt(useProjects.getState().reveal(project.id)) },
    ];
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>, node: TreeNode) {
    if (e.target !== e.currentTarget) return;
    const i = nodeRows.findIndex((r) => r.node.path === node.path);
    const expanded = node.kind === "dir" && open.has(node.path);
    let handled = true;
    switch (e.key) {
      case "ArrowDown":
        step(e, i, 1);
        break;
      case "ArrowUp":
        step(e, i, -1);
        break;
      case "Home":
        focusRow(nodeRows[0]?.node.path);
        break;
      case "End":
        focusRow(nodeRows.at(-1)?.node.path);
        break;
      case "ArrowRight":
        if (node.kind !== "dir") break;
        if (!expanded) toggle(node.path, true);
        else focusRow(node.children?.[0]?.path);
        break;
      case "ArrowLeft":
        if (expanded) toggle(node.path, false);
        else if (node.path.includes("/")) focusRow(parentOf(node.path));
        break;
      case "Enter":
        if (forSeveral(node.path)) break;
        selectFor(node.path);
        if (node.kind === "dir") toggle(node.path);
        else if (node.kind === "file") onOpenFile(node.path);
        break;
      case "F2":
        if (forSeveral(node.path)) break;
        void askName(node);
        break;
      case "Delete":
        void askDelete(node);
        break;
      case " ":
        if (e.ctrlKey) sel.toggleFocused();
        else handled = false;
        break;
      case "a":
      case "A":
        if (e.ctrlKey && !e.shiftKey && !e.altKey) sel.all();
        else handled = false;
        break;
      case "Escape":
        if (several) sel.one(node.path);
        else handled = false;
        break;
      case "ContextMenu":
        e.currentTarget.querySelector<HTMLElement>('[aria-haspopup="menu"]')?.click();
        break;
      case "F10":
        if (e.shiftKey) e.currentTarget.querySelector<HTMLElement>('[aria-haspopup="menu"]')?.click();
        else handled = false;
        break;
      default:
        handled = false;
    }
    if (handled) e.preventDefault();
  }

  function onClick(e: MouseEvent<HTMLDivElement>, node: TreeNode) {
    // Clicks inside the row's menu bubble through the React tree; only clicks on the row itself count.
    if (!e.currentTarget.contains(e.target as Node) || (e.target as HTMLElement).closest("button, input")) return;
    sel.pick(node.path, { ctrl: e.ctrlKey, shift: e.shiftKey });
    if (e.ctrlKey || e.shiftKey) return;
    if (node.kind === "dir") toggle(node.path);
    else if (node.kind === "file") onOpenFile(node.path);
  }

  function renderRow(r: Row) {
    if (!("node" in r)) {
      const label = r.adding === "file" ? "New file name" : "New folder name";
      return (
        <div key="adding" role="treeitem" aria-label={r.adding === "file" ? "New file" : "New folder"} aria-level={r.depth + 1} className={styles.row} style={{ paddingLeft: 8 + r.depth * 16 + 18 }}>
          <input
            className={styles.input}
            aria-label={label}
            autoFocus
            autoComplete="off"
            spellCheck={false}
            onKeyDown={(e) => {
              if (e.key === "Enter") void create(e.currentTarget.value);
              else if (e.key === "Escape") setAdding(null);
            }}
            onBlur={() => setAdding(null)}
          />
        </div>
      );
    }
    const { node, depth } = r;
    const isDir = node.kind === "dir";
    const expanded = isDir && open.has(node.path);
    const isMain = node.kind === "file" && node.path === project.default_root;
    const leftover = node.file_class === "generated";
    const unused = !leftover && deps !== null && isUnused(node);
    const unsaved = unsavedPaths.has(node.path);
    const Icon = iconFor(node, expanded);
    const name = [
      node.name,
      isMain && "main file",
      leftover && "leftover",
      unused && "unused",
      unsaved && "unsaved, draft kept",
    ]
      .filter(Boolean)
      .join(", ");
    return (
      <div
        key={node.path}
        role="treeitem"
        aria-label={name}
        aria-level={depth + 1}
        aria-selected={sel.selected.has(node.path)}
        aria-expanded={isDir ? expanded : undefined}
        data-path={node.path}
        tabIndex={node.path === tabbable ? 0 : -1}
        title={leftover ? LEFTOVER_TIP : unused && deps ? unusedTip(deps, isDir) : undefined}
        className={`${styles.row} ${sel.selected.has(node.path) ? styles.selected : ""} ${leftover ? styles.leftover : ""} ${unused ? styles.unused : ""} ${isDir && drag.folder === node.path ? styles.dropTarget : ""}`}
        style={{ paddingLeft: 8 + depth * 16 }}
        {...(node.kind !== "link" && renaming !== node.path && drag.rowProps(() => chosen(node).map((n) => n.path)))}
        onClick={(e) => onClick(e, node)}
        onFocus={(e) => e.target === e.currentTarget && sel.focus(node.path)}
        onKeyDown={(e) => onKeyDown(e, node)}
        onContextMenu={(e) => {
          e.preventDefault();
          e.currentTarget.querySelector<HTMLElement>('[aria-haspopup="menu"]')?.click();
        }}
      >
        <span className={styles.chevron} aria-hidden="true">
          {isDir && (expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />)}
        </span>
        <Icon size={16} aria-hidden="true" className={styles.icon} />
        {renaming === node.path ? (
          <input
            className={styles.input}
            aria-label={`New name for ${node.name}`}
            defaultValue={node.name}
            autoFocus
            autoComplete="off"
            spellCheck={false}
            onFocus={(e) => e.currentTarget.setSelectionRange(0, node.name.replace(/\.[^.]+$/, "").length)}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") void rename(node, e.currentTarget.value);
              else if (e.key === "Escape") setRenaming(null);
            }}
            onBlur={() => setRenaming(null)}
          />
        ) : (
          <span className={styles.name}>{node.name}</span>
        )}
        {isMain && (
          <span className={styles.tag}>
            <Star size={12} aria-hidden="true" fill="currentColor" />
            main
          </span>
        )}
        {leftover && <span className={styles.tag}>leftover</span>}
        {unused && <span className={styles.tag}>unused</span>}
        {unsaved && (
          <>
            <span className={styles.dot} aria-hidden="true" />
            <span className={styles.srOnly}>unsaved, draft kept</span>
          </>
        )}
        <span className={styles.menu}>
          <Menu label={`Actions for ${node.name}`} items={menuItems(node)} triggerTabIndex={-1} onOpen={() => selectFor(node.path)} />
        </span>
      </div>
    );
  }

  return (
    <div className={styles.tree}>
      <header className={styles.header}>
        <h2 className={styles.title}>Files</h2>
        <Button variant="ghost" size="sm" className={styles.iconButton} aria-label="Add files…" title="Add files…" disabled={add.busy} onClick={() => picker.current?.click()}>
          <Upload size={14} aria-hidden="true" />
        </Button>
        <input
          ref={picker}
          type="file"
          multiple
          hidden
          aria-label="Choose files to add"
          onChange={(e) => {
            void add.addFiles(Array.from(e.target.files ?? []), selectedFolder());
            e.target.value = ""; // lets the same file be chosen again
          }}
        />
        <Button variant="ghost" size="sm" className={styles.iconButton} aria-label="New file" title="New file" onClick={() => startAdding("file")}>
          <FilePlus size={14} aria-hidden="true" />
        </Button>
        <Button variant="ghost" size="sm" className={styles.iconButton} aria-label="New folder" title="New folder" onClick={() => startAdding("folder")}>
          <FolderPlus size={14} aria-hidden="true" />
        </Button>
        <Menu
          label="File tree options"
          items={[{ label: "Hide unused", icon: hideUnused ? Check : undefined, onSelect: () => setHideUnused((v) => !v) }]}
        />
      </header>
      {error && (
        <p className={styles.error} role="alert">
          <CircleAlert size={14} aria-hidden="true" className={styles.errorIcon} />
          {error}
        </p>
      )}
      {loadFailed && !tree ? (
        <p className={styles.note}>
          Could not read the project files.{" "}
          <button type="button" className={styles.link} onClick={() => void reload()}>
            Try again
          </button>
        </p>
      ) : !tree ? (
        <p className={styles.note}>Loading files…</p>
      ) : (
        <div
          ref={list}
          role="tree"
          aria-label="Project files"
          aria-multiselectable="true"
          className={`${styles.list} ${drag.folder === "" ? styles.dropTarget : ""}`}
          {...drag.listProps}
        >
          {rows.map(renderRow)}
          {tree.root.children?.length === 0 && !adding && <p className={styles.note}>This folder is empty.</p>}
        </div>
      )}
      <p className={styles.srOnly} role="status">
        {top.size > 0 && `${top.size} ${top.size === 1 ? "item" : "items"} selected`}
      </p>
      {tree?.truncated && <p className={styles.note}>Only the first files are shown: the folder is very large.</p>}
      {drag.label}
      {add.dialog}
      {moves.dialog}
      {moving && tree && (
        <MoveToPicker
          root={tree.root}
          paths={moving.nodes.map((n) => n.path)}
          onPick={(folder) => void moveTo(moving.nodes.map((n) => n.path), folder)}
          onClose={() => setMoving(null)}
        />
      )}
      <Dialog
        title={deleting ? `Delete ${deleting.nodes.length === 1 ? deleting.nodes[0].name : `${deleting.nodes.length} items`}?` : "Delete"}
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        initialFocus={cancel}
        footer={
          <>
            <Button ref={cancel} onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => deleting && void trash(deleting.nodes)}>
              Move to Recycle Bin
            </Button>
          </>
        }
      >
        {deleting && deleting.nodes.length > 1
          ? `The items${deleting.nodes.some((n) => n.kind === "dir") ? ", and everything in the folders," : ""} go to the Recycle Bin. You can restore them from there.`
          : deleting?.nodes[0].kind === "dir"
            ? "The folder and everything in it go to the Recycle Bin. You can restore them from there."
            : "The file goes to the Recycle Bin. You can restore it from there."}
      </Dialog>
    </div>
  );
}
