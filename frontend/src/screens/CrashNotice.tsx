import type { ReactNode } from "react";
import { Banner } from "../components/Banner";
import { useRestore } from "../restore";

/** Spec 9 and 12: after an abnormal exit, says how many files came back from drafts. Dismissible. `fallback` is the next banner in order. */
export function CrashNotice({ fallback = null }: { fallback?: ReactNode }) {
  const files = useRestore((s) => s.notice);
  if (!files) return fallback;
  return (
    <Banner kind="info" onDismiss={() => useRestore.setState({ notice: null })}>
      The app didn't close properly last time. Your unsaved work has been restored: {files} {files === 1 ? "file" : "files"}, marked
      with a dot.
    </Banner>
  );
}
