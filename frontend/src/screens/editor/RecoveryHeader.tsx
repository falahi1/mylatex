import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import styles from "./Recovery.module.css";

const DAY_MS = 86_400_000;
const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

/** "14:09" today, "yesterday 17:42", otherwise "3 Nov 21:15". */
export function draftTime(iso: string, now: Date = new Date()): string {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "an earlier session";
  const hm = t.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
  const days = Math.round((startOfDay(now) - startOfDay(t)) / DAY_MS);
  if (days <= 0) return hm;
  if (days === 1) return `yesterday ${hm}`;
  return `${t.toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${hm}`;
}

interface Props {
  icon: LucideIcon;
  headingId: string;
  title: string;
  children: ReactNode;
}

/** The header of a recovery view: an icon, what happened, and what you can do about it. */
export function RecoveryHeader({ icon: Icon, headingId, title, children }: Props) {
  return (
    <div className={styles.head}>
      <Icon className={styles.headIcon} size={16} strokeWidth={1.75} aria-hidden="true" />
      <div className={styles.headText}>
        <h2 id={headingId} className={styles.title}>
          {title}
        </h2>
        <p className={styles.body}>{children}</p>
      </div>
    </div>
  );
}
