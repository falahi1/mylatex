import { X } from "lucide-react";
import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { focusablesIn } from "./focus";
import styles from "./Dialog.module.css";

interface DialogProps {
  title: string;
  open: boolean;
  onClose: () => void;
  /** Element to focus on open; defaults to the first control in the body or footer. */
  initialFocus?: RefObject<HTMLElement | null>;
  footer?: ReactNode;
  /** For side-by-side content: up to 1100 px instead of 480. */
  wide?: boolean;
  /** False while the work inside can't be stopped: no Close button, and Esc does nothing. */
  closable?: boolean;
  children: ReactNode;
}

export function Dialog({ title, open, onClose, initialFocus, footer, wide, closable = true, children }: DialogProps) {
  const titleId = useId();
  const box = useRef<HTMLDivElement>(null);

  // initialFocus is a ref that is read once, when the dialog opens.
  useEffect(() => {
    if (!open || !box.current) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const list = focusablesIn(box.current);
    const target = initialFocus?.current ?? list.find((el) => el.dataset.close === undefined) ?? list[0] ?? box.current;
    target.focus();
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // A control that was focused and then disabled (an Install button mid-install) stops receiving keys in a browser;
  // the dialog box takes the focus so Tab and Esc still reach onKeyDown. So it does when the focus was lost to the
  // page body (a focused control was removed). Focus elsewhere is left alone.
  useEffect(() => {
    const active = document.activeElement;
    const lost = active === null || active === document.body;
    const disabledInside = box.current?.contains(active) && active instanceof HTMLElement && active.matches(":disabled");
    if (open && box.current && (lost || disabledInside)) box.current.focus();
  });

  if (!open) return null;

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (closable) onClose();
      return;
    }
    if (e.key !== "Tab" || !box.current) return;
    const list = focusablesIn(box.current);
    if (list.length === 0) {
      e.preventDefault();
      return;
    }
    const first = list[0];
    const last = list[list.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === box.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return createPortal(
    <div className={styles.scrim}>
      <div
        ref={box}
        className={wide ? `${styles.dialog} ${styles.wide}` : styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <header className={styles.header}>
          <h2 id={titleId} className={styles.title}>
            {title}
          </h2>
          {closable && (
            <button type="button" className={styles.close} data-close="" aria-label="Close" onClick={onClose}>
              <X size={16} aria-hidden="true" />
            </button>
          )}
        </header>
        <div className={styles.body}>{children}</div>
        {footer && <footer className={styles.footer}>{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}
