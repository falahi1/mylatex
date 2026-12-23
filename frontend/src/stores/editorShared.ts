import { api, ApiError } from "../api/client";
import { useConnection } from "./connection";
import type { Tab } from "./editor";

export const nameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);
/** A path as a query value; its slashes can stay. */
export const query = (path: string) => encodeURIComponent(path).replace(/%2F/g, "/");
/** Deletes the stored draft of a path; one left behind does no harm, so a failure is not told. */
export const dropDraft = (projectId: string, path: string) =>
  api.del(`/projects/${projectId}/draft?path=${query(path)}`).catch(() => {});

const partsOf = (path: string) => path.replaceAll("\\", "/").replace(/^\.\//, "").split("/");

/** What follows `folder` in `path`: [] for the same path, null when it isn't there or below. Case is ignored, as Windows does. */
function below(path: string, folder: string): string[] | null {
  const parts = partsOf(path);
  const top = partsOf(folder);
  return top.every((p, i) => p.toLowerCase() === parts[i]?.toLowerCase()) ? parts.slice(top.length) : null;
}

export const samePath = (a: string, b: string) => below(a, b)?.length === 0;
export const isWithin = (path: string, folder: string) => below(path, folder) !== null;

/** Where `path` is once the file or folder `from` is at `to`; null when that doesn't change it. */
export function movedPath(path: string, from: string, to: string): string | null {
  const rest = below(path, from);
  const next = rest && [to, ...rest].join("/");
  return next === path ? null : next;
}

export const bodyOf = (t: Tab, text = t.text) => ({ path: t.path, content: text, base_hash: t.baseHash, encoding: t.encoding, eol: t.eol });

let tabs = 0;
/** The id of a new tab. */
export const newTabId = () => ++tabs;

/** A tab that can be saved: "normal", or showing an old version (its own text is still the current text). */
export const settled = (t: Tab | undefined) => t?.state === "normal" || t?.state === "history";

/** The old version goes with the "history" state, so the History list marks no stale version and the tab can't come back in it. */
export const tidy = (t: Tab): Tab => (t.state !== "history" && t.history ? { ...t, history: undefined } : t);

/** A tab as it is kept when closed: back on its current text. */
export const keptOf = (t: Tab): Tab => (t.state === "history" ? { ...t, state: "normal", history: undefined } : t);

export function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** Why a file OneDrive couldn't fetch failed, to follow "<name>: " (no final period). */
export const CLOUD_UNAVAILABLE =
  "it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again";

/** Why opening or saving a file failed, to follow "Couldn't … <name>: " (the backend's message names the file itself). */
export function why(e: unknown): string {
  return e instanceof ApiError && e.code === "cloud_file_unavailable" ? CLOUD_UNAVAILABLE : message(e);
}

export function refuseWhileDown() {
  if (useConnection.getState().state === "down") throw new ApiError(0, "down", "Saving is paused while the app is out of contact");
}
