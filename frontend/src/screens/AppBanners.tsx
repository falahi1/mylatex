import { useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { AppNotice, UnfinishedMove } from "../api/types";
import { Banner } from "../components/Banner";
import { useAppNotices } from "../stores/appNotices";
import { useProjects } from "../stores/projects";
import { notify } from "./Notices";

const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");

/** Spec 12: MiKTeX's package list is missing. Refresh rebuilds it (it installs nothing), then TeX is checked again. */
export function PackageListBanner({ fallback = null }: { fallback?: ReactNode }) {
  const missing = useProjects((s) => s.tex?.package_db_ok === false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!missing) return fallback;

  async function refresh() {
    setBusy(true);
    setError(null);
    try {
      await api.post("/tex/packages/refresh-database");
      await useProjects.getState().recheckTex();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Banner kind="warning" action={{ label: busy ? "Refreshing…" : "Refresh", onClick: () => void refresh() }}>
      MiKTeX's package list is missing, so builds may not find packages. Refresh rebuilds the list; it installs nothing.
      {error && ` Couldn't refresh it: ${error}`}
    </Banner>
  );
}

const RESTORED =
  "The project list was restored from a backup. Recent changes to it may be missing; your files are untouched.";
const RESET =
  "The project list was damaged and no backup could be used, so it started empty. Use Open folder to add your projects again; your files are untouched.";

const NAMED = 3;
const some = (names: string[]) =>
  names.slice(0, NAMED).join(", ") + (names.length > NAMED ? ` and ${names.length - NAMED} more` : "");

const cutShort = ({ project, items, aside }: UnfinishedMove) =>
  `MyLaTeX stopped while moving files in ${project}, so the move may be half done. ` +
  `Check ${some(items.map(([from, to]) => `${from} → ${to}`))}.` +
  (aside.length ? ` Replaced files may still be set aside as ${some(aside)}.` : "");

/** Spec 12: the start-up notices of the backend, one at a time: the database ones first, then a move that was cut
 * short, then the failed backup, then the old data folder,
 * then the earlier versions' PDFs (spec 5.2 of the agent integration design). */
export function AppNoticeBanners() {
  const notices = useAppNotices((s) => s.notices);
  const dismissed = useAppNotices((s) => s.dismissed);
  const dismiss = useAppNotices((s) => s.dismiss);
  const gone = useAppNotices((s) => s.gone);
  const shown = <C extends AppNotice["code"]>(code: C) =>
    notices.find((n): n is AppNotice & { code: C } => n.code === code && !dismissed.includes(code));

  if (gone) return <Banner kind="info" onDismiss={() => useAppNotices.setState({ gone: null })}>{gone}</Banner>;

  const restored = shown("database_restored");
  if (restored) return <Banner kind="info" onDismiss={() => dismiss(restored.code)}>{RESTORED}</Banner>;
  const reset = shown("database_reset");
  if (reset) return <Banner kind="info" onDismiss={() => dismiss(reset.code)}>{RESET}</Banner>;
  const unfinished = shown("unfinished_move");
  if (unfinished) {
    return (
      <Banner
        kind="warning"
        onDismiss={() => {
          // Not `dismiss`: that would also hide the notice about a later move, after another crash.
          useAppNotices.setState({ notices: notices.filter((n) => n !== unfinished) });
          api.post("/app/dismiss-unfinished-move").catch(() => {}); // it shows again at the next start
        }}
      >
        {unfinished.detail.moves.map(cutShort).join(" ")}
      </Banner>
    );
  }
  const backup = shown("backup_failed");
  if (backup) {
    return (
      <Banner kind="warning" onDismiss={() => dismiss(backup.code)}>
        {backup.message}
      </Banner>
    );
  }
  if (shown("old_data_folder")) {
    return (
      <Banner
        kind="warning"
        action={{
          label: "Show folder",
          onClick: () => void api.post("/app/open-old-data-dir").catch((e) => notify({ text: messageOf(e) })),
        }}
      >
        An old data folder was found in the app's code folder. The app now keeps its data elsewhere.
      </Banner>
    );
  }
  const oldOutput = shown("old_output_folder");
  if (oldOutput?.detail) {
    return (
      <Banner
        kind="info"
        action={{
          label: "Show folder",
          onClick: () => void api.post("/app/open-old-output-dir").catch((e) => notify({ text: messageOf(e) })),
        }}
        onDismiss={() => {
          dismiss(oldOutput.code);
          api.post("/app/dismiss-old-output-folder").catch(() => {}); // it shows again at the next start
        }}
      >
        PDFs from earlier versions are still in <span translate="no">{oldOutput.detail.path}</span>. New builds are kept inside the app; use Save PDF
        to put a copy where you want.
      </Banner>
    );
  }
  return null;
}
