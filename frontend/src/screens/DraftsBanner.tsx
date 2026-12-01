import type { ReactNode } from "react";
import { Banner } from "../components/Banner";
import { useEditor } from "../stores/editor";

const hhmm = (at: number) => new Date(at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });

/** Spec 12: drafts can't be stored. Goes away by itself after the next stored draft. `fallback` is the next banner in order. */
export function DraftsBanner({ fallback = null }: { fallback?: ReactNode }) {
  const full = useEditor((s) => s.drafts.diskFull);
  const at = useEditor((s) => s.drafts.lastStoredAt);
  if (!full) return fallback;
  return (
    <Banner kind="error">
      Can't store recovery copies: the disk is full.{" "}
      {at === null ? "No copy has been stored since this window opened." : `The last copy was stored at ${hhmm(at)}.`} Free some
      space on the disk; your edits are still in this window.
    </Banner>
  );
}
