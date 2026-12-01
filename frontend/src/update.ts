import { create } from "zustand";
import { api } from "./api/client";
import type { AppStatus } from "./api/types";
import { useConnection } from "./stores/connection";
import { flushDrafts } from "./stores/editor";

/** A window hidden for longer than this checks for a new interface when it is shown again. */
export const HIDDEN_RELOAD_MS = 60_000;

interface UpdateStore {
  /** The backend now serves a different interface than this window loaded. */
  updated: boolean;
  /** The last Reload did not go ahead because some draft could not be stored. */
  reloadBlocked: boolean;
}

export const useUpdate = create<UpdateStore>(() => ({ updated: false, reloadBlocked: false }));

let recorded: string | null = null;

export function resetUpdateWatch() {
  recorded = null;
  useUpdate.setState({ updated: false, reloadBlocked: false });
}

async function check() {
  if (useUpdate.getState().updated) return;
  let build: string | null | undefined;
  try {
    build = (await api.get<AppStatus>("/app/status")).ui_build;
  } catch {
    return; // unreachable, or a session the restarted app no longer knows: nothing to compare
  }
  if (build == null) return;
  if (recorded === null) {
    recorded = build; // the first answer is the interface this window runs
    return;
  }
  if (build !== recorded) {
    void flushDrafts(); // nothing typed is lost whatever the user does next
    useUpdate.setState({ updated: true });
  }
}

/** Records the build this window runs, then looks again after a reconnect and after a long time hidden. Returns the stop function. */
export function startUpdateWatch(): () => void {
  void check();
  let hiddenAt: number | null = null;
  const unsubscribe = useConnection.subscribe((s, prev) => {
    if (s.state === "connected" && prev.state !== "connected") void check();
  });
  const onVisibility = () => {
    if (document.hidden) {
      hiddenAt = Date.now();
      return;
    }
    if (hiddenAt !== null && Date.now() - hiddenAt > HIDDEN_RELOAD_MS) void check();
    hiddenAt = null;
  };
  document.addEventListener("visibilitychange", onVisibility);
  return () => {
    unsubscribe();
    document.removeEventListener("visibilitychange", onVisibility);
  };
}

/**
 * Loads the app afresh. The banner only shows after /app/status answered, so this window's session is
 * still valid for this backend process and a plain reload gets the new index.html (sent no-cache).
 */
export async function reloadInterface() {
  // A request still in flight is cancelled by the reload, so wait for the drafts; never reload over unsent text.
  const stored = await flushDrafts();
  useUpdate.setState({ reloadBlocked: !stored });
  if (stored) location.reload();
}
