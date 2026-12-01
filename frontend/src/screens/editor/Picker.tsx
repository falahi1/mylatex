import { useId, useMemo, useState, type KeyboardEvent } from "react";
import { Dialog } from "../../components/Dialog";
import { Kbd } from "../../components/Kbd";
import styles from "./Picker.module.css";

export interface PickerItem {
  id: string;
  label: string;
  kbd?: string;
}

interface PickerProps {
  title: string;
  placeholder: string;
  emptyText: string;
  items: PickerItem[];
  onPick: (id: string) => void;
  onClose: () => void;
}

/** A filter box over a list: the shared body of quick open and the command palette. */
export function Picker({ title, placeholder, emptyText, items, onPick, onClose }: PickerProps) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? items.filter((i) => i.label.toLowerCase().includes(q)) : items;
  }, [items, query]);
  const at = Math.min(active, shown.length - 1);

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (shown.length) setActive((at + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
    } else if (e.key === "Enter" && shown[at]) {
      e.preventDefault();
      onClose();
      onPick(shown[at].id);
    }
  }

  return (
    <Dialog title={title} open onClose={onClose}>
      <input
        role="combobox"
        aria-expanded="true"
        aria-controls={listId}
        aria-activedescendant={shown[at] ? `${listId}-${at}` : undefined}
        aria-autocomplete="list"
        aria-label={title}
        className={styles.input}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
        }}
        onKeyDown={onKeyDown}
      />
      <div id={listId} role="listbox" aria-label={title} className={styles.list}>
        {shown.map((item, i) => (
          <div
            key={item.id}
            id={`${listId}-${i}`}
            role="option"
            aria-selected={i === at}
            className={`${styles.option} ${i === at ? styles.active : ""}`}
            onMouseMove={() => setActive(i)}
            onClick={() => {
              onClose();
              onPick(item.id);
            }}
          >
            <span className={styles.label}>{item.label}</span>
            {item.kbd && <Kbd>{item.kbd}</Kbd>}
          </div>
        ))}
        {shown.length === 0 && <p className={styles.empty}>{emptyText}</p>}
      </div>
    </Dialog>
  );
}
