import { Ellipsis, type LucideIcon } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Kbd } from "./Kbd";
import styles from "./Menu.module.css";

export type MenuItem =
  /** indent: a row under a heading or a parent row; it keeps an icon's room, so checked and unchecked rows line up. */
  | {
      label: string;
      icon?: LucideIcon;
      onSelect: () => void;
      danger?: boolean;
      hint?: string;
      kbd?: string;
      indent?: boolean;
      /** The arrow keys still reach it, but it can't be chosen. */
      disabled?: boolean;
    }
  /** A label over the rows that follow; it can't be chosen. */
  | { heading: string }
  | "separator";

interface MenuProps {
  items: MenuItem[];
  /** Accessible name of the trigger and the menu. */
  label: string;
  /** Replaces the "more" icon; the trigger then takes the width of its content. */
  triggerContent?: ReactNode;
  triggerClassName?: string;
  /** Which edge of the trigger the menu lines up with; "end" by default. */
  align?: "start" | "end";
  /** 0 by default; -1 keeps the trigger out of the tab order inside a roving-focus widget. */
  triggerTabIndex?: number;
  /** The trigger can't be opened; triggerTitle says why. */
  disabled?: boolean;
  triggerTitle?: string;
  /** Called each time the menu opens. */
  onOpen?: () => void;
}

/** The CSS zoom in force on el (1 where the browser doesn't report it, as in tests). */
function zoomOf(el: HTMLElement): number {
  return el.currentCSSZoom || 1;
}

export function Menu({ items, label, triggerContent, triggerClassName, align = "end", triggerTabIndex, disabled, triggerTitle, onOpen }: MenuProps) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; right?: number; left?: number; maxHeight?: number }>({ top: 0, right: 0 });
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);

  function show() {
    const t = trigger.current;
    if (t) {
      // ui.scale is CSS zoom on the root: rectangles are in window pixels, the menu's top/left/right in zoomed ones.
      const r = t.getBoundingClientRect();
      const z = zoomOf(t);
      // A tall menu scrolls inside the window; calc(100vh) would be scaled by the zoom, so the limit is set here.
      setPos({ maxHeight: (window.innerHeight - 8) / z, top: (r.bottom + 2) / z, ...(align === "start" ? { left: r.left / z } : { right: (window.innerWidth - r.right) / z }) });
    }
    setOpen(true);
    onOpen?.();
  }

  // Keep the menu inside the window: a trigger near the left edge would push a right-aligned menu off-screen, and
  // one near the bottom edge opens the menu above it (or as low as the window allows).
  useLayoutEffect(() => {
    const el = popup.current;
    const r = trigger.current?.getBoundingClientRect();
    if (!open || !el || !r) return;
    const m = el.getBoundingClientRect();
    const edge = 4;
    const left = Math.max(edge, Math.min(m.left, window.innerWidth - edge - m.width));
    let top = m.top;
    if (m.bottom > window.innerHeight - edge) {
      const above = r.top - 2 - m.height;
      top = above >= edge ? above : Math.max(edge, window.innerHeight - edge - m.height);
    }
    const z = zoomOf(el);
    if (left !== m.left || top !== m.top) setPos((p) => ({ maxHeight: p.maxHeight, top: top / z, left: left / z }));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    popup.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    const away = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!popup.current?.contains(t) && !trigger.current?.contains(t)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  function close(refocus: boolean) {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const buttons = Array.from(popup.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    const at = buttons.indexOf(document.activeElement as HTMLElement);
    const go = (i: number) => {
      e.preventDefault();
      const next = buttons[(i + buttons.length) % buttons.length];
      next?.focus();
      next?.scrollIntoView?.({ block: "nearest" });
    };
    if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at < 0 ? -1 : at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(-1);
    else if (e.key === "Escape") {
      e.preventDefault();
      close(true);
    } else if (e.key === "Tab") close(false);
    // The menu is portalled, but React still bubbles its keys to the row that holds the trigger.
    if (e.key !== "Tab") e.stopPropagation();
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={[triggerContent ? styles.wide : styles.trigger, triggerClassName].filter(Boolean).join(" ")}
        tabIndex={triggerTabIndex}
        aria-label={label}
        disabled={disabled}
        title={triggerTitle}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => (open ? close(false) : show())}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            show();
          }
        }}
      >
        {triggerContent ?? <Ellipsis size={16} aria-hidden="true" />}
      </button>
      {open &&
        createPortal(
          <div
            ref={popup}
            className={styles.menu}
            role="menu"
            aria-label={label}
            style={{ ...pos, overflowY: "auto" }}
            onKeyDown={onKeyDown}
          >
            {items.map((item, i) =>
              item === "separator" ? (
                <div key={i} className={styles.separator} role="separator" />
              ) : "heading" in item ? (
                <div key={i} className={styles.heading} role="presentation">
                  {item.heading}
                </div>
              ) : (
                <button
                  key={i}
                  type="button"
                  role="menuitem"
                  tabIndex={-1}
                  aria-disabled={item.disabled || undefined}
                  className={[styles.item, item.danger && styles.danger, item.indent && styles.indent].filter(Boolean).join(" ")}
                  onClick={() => {
                    if (item.disabled) return;
                    close(true);
                    item.onSelect();
                  }}
                >
                  {item.icon ? <item.icon size={14} aria-hidden="true" /> : item.indent && <span className={styles.iconRoom} aria-hidden="true" />}
                  <span className={styles.itemLabel}>{item.label}</span>
                  {item.hint && <span className={styles.hint}>{item.hint}</span>}
                  {item.kbd && <Kbd>{item.kbd}</Kbd>}
                </button>
              ),
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
