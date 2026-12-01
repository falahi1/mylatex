import { CircleAlert, Info, TriangleAlert, WifiOff, X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";
import styles from "./Banner.module.css";

type Kind = "error" | "warning" | "info" | "down";

interface BannerProps {
  kind: Kind;
  children: ReactNode;
  action?: { label: string; onClick: () => void };
  onDismiss?: () => void;
}

const ICONS = { error: CircleAlert, warning: TriangleAlert, info: Info, down: WifiOff };

export function Banner({ kind, children, action, onDismiss }: BannerProps) {
  const Icon = ICONS[kind];
  return (
    <div className={`${styles.banner} ${styles[kind]}`} role={kind === "down" || kind === "error" ? "alert" : "status"}>
      <Icon className={styles.icon} size={16} aria-hidden="true" />
      <p className={styles.text}>{children}</p>
      {action && (
        <Button size="sm" onClick={action.onClick}>
          {action.label}
        </Button>
      )}
      {onDismiss && (
        <button type="button" className={styles.dismiss} aria-label="Dismiss" onClick={onDismiss}>
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
