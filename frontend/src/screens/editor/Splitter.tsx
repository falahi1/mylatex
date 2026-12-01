import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import styles from "./Splitter.module.css";

export const KEY_STEP_PX = 16;

interface SplitterProps {
  /** "vertical" is an upright line between two columns; "horizontal" a flat line between two rows. */
  orientation: "vertical" | "horizontal";
  label: string;
  /** Size in px of the pane this divider resizes. */
  value: number;
  min: number;
  /** The side the pane grows towards when the divider moves that way. */
  grows: "right" | "left" | "down" | "up";
  onChange: (px: number) => void;
  /** Double-click. */
  onReset: () => void;
}

/**
 * A divider with a 7 px grab area. react-resizable-panels (v4) sizes panes in percent and has no
 * 16 px key step, so this small component does it in pixels, which is what the session stores.
 */
export function Splitter({ orientation, label, value, min, grows, onChange, onReset }: SplitterProps) {
  const drag = useRef<{ from: number; start: number } | null>(null);
  const vertical = orientation === "vertical";
  // +1 when moving right or down makes the pane bigger, -1 when it makes it smaller.
  const sign = grows === "right" || grows === "down" ? 1 : -1;
  const next = (px: number) => onChange(Math.max(min, Math.round(px)));

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const toward = vertical ? { ArrowRight: 1, ArrowLeft: -1 } : { ArrowDown: 1, ArrowUp: -1 };
    const dir = (toward as Record<string, number | undefined>)[e.key];
    if (dir === undefined) return;
    e.preventDefault();
    next(value + dir * sign * KEY_STEP_PX);
  }

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    drag.current = { from: vertical ? e.clientX : e.clientY, start: value };
    document.body.style.userSelect = "none"; // no text selection while dragging
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return;
    const at = vertical ? e.clientX : e.clientY;
    next(drag.current.start + (at - drag.current.from) * sign);
  }

  function endDrag(e: PointerEvent<HTMLDivElement>) {
    drag.current = null;
    document.body.style.userSelect = "";
    e.currentTarget.releasePointerCapture?.(e.pointerId);
  }

  return (
    <div
      role="separator"
      aria-orientation={vertical ? "vertical" : "horizontal"}
      aria-label={label}
      aria-valuenow={Math.round(value)}
      aria-valuemin={min}
      tabIndex={0}
      className={`${styles.splitter} ${vertical ? styles.vertical : styles.horizontal}`}
      onKeyDown={onKeyDown}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onDoubleClick={onReset}
    />
  );
}
