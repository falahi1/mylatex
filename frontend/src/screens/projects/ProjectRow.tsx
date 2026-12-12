import { Check, CircleAlert, Copy, FolderMinus, FolderOpen, FolderSearch, Minus, Pencil, Pin, PinOff, SquareArrowOutUpRight, Trash2, X } from "lucide-react";
import type { KeyboardEvent } from "react";
import type { BuildSummary, ProjectOut } from "../../api/types";
import { Button } from "../../components/Button";
import { Menu, type MenuItem } from "../../components/Menu";
import { describeBuild, formatWhen } from "./format";
import styles from "./ProjectRow.module.css";

export interface RowActions {
  onSelect: () => void;
  onOpen: (newWindow: boolean) => void;
  onPin: (on: boolean) => void;
  onLocate: () => void;
  onReveal: () => void;
  onRevealOutput: () => void;
  onRename: () => void;
  onDuplicate: () => void;
  onRemove: () => void;
  onDelete: () => void;
}

interface ProjectRowProps extends RowActions {
  project: ProjectOut;
  selected: boolean;
  tabbable: boolean;
  drafts: number;
  build: BuildSummary | null | undefined;
  onArrow: (delta: 1 | -1) => void;
}

const BUILD_ICON = { built: Check, failed: X, other: Minus, never: Minus };

export function ProjectRow(props: ProjectRowProps) {
  const { project: p, selected, tabbable, drafts, build } = props;
  const now = new Date();

  function onKeyDown(e: KeyboardEvent<HTMLTableRowElement>) {
    if (e.target !== e.currentTarget) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      props.onArrow(e.key === "ArrowDown" ? 1 : -1);
    } else if (e.key === "Enter" && !p.missing) {
      e.preventDefault();
      props.onOpen(e.shiftKey);
    } else if (e.key === "F2" && !p.missing) {
      e.preventDefault();
      props.onRename();
    }
  }

  const pinItem: MenuItem = {
    label: p.pinned ? "Unpin" : "Pin",
    icon: p.pinned ? PinOff : Pin,
    onSelect: () => props.onPin(!p.pinned),
  };
  const removeItem: MenuItem = {
    label: "Remove from list…",
    icon: FolderMinus,
    onSelect: props.onRemove,
    hint: "Your files stay where they are",
  };
  const items: MenuItem[] = p.missing
    ? [pinItem, "separator", removeItem]
    : [
        { label: "Open in new window", icon: SquareArrowOutUpRight, onSelect: () => props.onOpen(true), kbd: "Shift+Enter" },
        pinItem,
        "separator",
        { label: "Show folder in Explorer", icon: FolderOpen, onSelect: props.onReveal },
        { label: "Open output folder", icon: FolderOpen, onSelect: props.onRevealOutput },
        "separator",
        { label: "Rename…", icon: Pencil, onSelect: props.onRename, kbd: "F2" },
        { label: "Duplicate", icon: Copy, onSelect: props.onDuplicate },
        "separator",
        removeItem,
        {
          label: "Delete project…",
          icon: Trash2,
          onSelect: props.onDelete,
          danger: true,
          hint: "Moves the folder and its PDFs to the Recycle Bin",
        },
      ];

  const unsaved = drafts === 1 ? "1 unsaved draft kept" : `${drafts} unsaved drafts kept`;
  const how = describeBuild(build, now);
  const BuildIcon = BUILD_ICON[how.kind];

  return (
    <tr
      className={styles.row}
      data-id={p.id}
      aria-selected={selected}
      tabIndex={tabbable ? 0 : -1}
      onKeyDown={onKeyDown}
      onClick={props.onSelect}
    >
      <td className={styles.pinCell}>
        <button
          type="button"
          className={`${styles.iconButton} ${p.pinned ? styles.pinned : ""}`}
          aria-label={`${p.pinned ? "Unpin" : "Pin"} ${p.name}`}
          aria-pressed={p.pinned}
          onClick={() => props.onPin(!p.pinned)}
        >
          <Pin size={14} aria-hidden="true" />
        </button>
      </td>
      <td className={styles.nameCell}>
        {/* Only the name shrinks and is cut; the badge and the unsaved dot always show. */}
        <div className={styles.nameLine}>
          {p.missing ? (
            <span className={styles.name}>{p.name}</span>
          ) : (
            <button type="button" className={styles.nameButton} onClick={() => props.onOpen(false)}>
              {p.name}
            </button>
          )}
          {p.trust === "restricted" && <span className={styles.badge}>Restricted</span>}
          {drafts > 0 && !p.missing && (
            <span className={styles.unsaved}>
              <span className={styles.dot} aria-hidden="true" />
              <span className={styles.srOnly}>unsaved, draft kept</span>
            </span>
          )}
        </div>
      </td>
      {p.missing ? (
        <td colSpan={2} className={styles.missingCell}>
          {/* Only the words shrink and are cut; Locate… always shows whole. Remove from list… is in the row's menu. */}
          <div className={styles.missingLine}>
            <CircleAlert size={14} className={styles.missingIcon} aria-hidden="true" />
            <span className={styles.missingText}>Folder not found{drafts > 0 ? ` · ${unsaved}` : ""}</span>
            <Button size="sm" onClick={props.onLocate}>
              <FolderSearch size={14} aria-hidden="true" />
              Locate…
            </Button>
          </div>
        </td>
      ) : (
        <>
          <td className={styles.folderCell}>
            <span className={styles.path} style={{ direction: "rtl" }} title={p.path}>
              <bdi>{p.path}</bdi>
            </span>
          </td>
          <td className={styles.mainCell}>{p.default_root ?? "–"}</td>
        </>
      )}
      <td className={`${styles.buildCell} ${styles[how.kind]}`}>
        {!p.missing && (
          <>
            <BuildIcon size={14} aria-hidden="true" />
            <span>{how.text}</span>
          </>
        )}
      </td>
      <td className={styles.openedCell}>{formatWhen(p.last_opened_at, now)}</td>
      <td className={styles.menuCell}>
        <Menu label={`Actions for ${p.name}`} items={items} />
      </td>
    </tr>
  );
}
