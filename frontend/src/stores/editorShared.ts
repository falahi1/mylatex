import { ApiError } from "../api/client";
import { useConnection } from "./connection";
import type { Tab } from "./editor";

export const nameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);
/** A path as a query value; its slashes can stay. */
export const query = (path: string) => encodeURIComponent(path).replace(/%2F/g, "/");
export const bodyOf = (t: Tab, text = t.text) => ({ path: t.path, content: text, base_hash: t.baseHash, encoding: t.encoding, eol: t.eol });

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
