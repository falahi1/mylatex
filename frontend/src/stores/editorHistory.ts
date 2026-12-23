import { api, ApiError } from "../api/client";
import type { Eol, EditorCtx, EditorStore, SaveResult } from "./editor";
import { message, nameOf, refuseWhileDown, settled } from "./editorShared";

/* Spec 9 file history: an old version shown read-only in its tab, and restoring it. */

/** The old version a tab in the "history" state shows; the tab's own text is untouched, so unsaved edits stay. */
export interface HistoryVersion {
  entryId: string;
  text: string;
  encoding: string;
  eol: Eol;
  createdAt: string;
}

/** backend HistoryContentOut (GET /projects/{id}/history/{entry}) */
interface HistoryContentOut {
  content: string;
  encoding: string;
  eol: Eol;
  created_at: string;
}

type HistoryActions = Pick<EditorStore, "viewVersion" | "leaveHistory" | "restoreVersion">;

export function historyActions({ get, set, tabOf, pathOf, patch, sender, requeue, hold }: EditorCtx): HistoryActions {
  return {
    viewVersion: async (path, entryId) => {
      const projectId = get().projectId;
      if (!projectId || !settled(tabOf(path))) return;
      try {
        const v = await api.get<HistoryContentOut>(`/projects/${projectId}/history/${entryId}`);
        if (get().projectId !== projectId || !settled(tabOf(path))) return;
        patch(path, { state: "history", history: { entryId, text: v.content, encoding: v.encoding, eol: v.eol, createdAt: v.created_at } });
      } catch (e) {
        if (get().projectId === projectId) set({ error: `Couldn't open that version of ${nameOf(path)}: ${message(e)}.` });
      }
    },

    leaveHistory: (path) => {
      if (tabOf(path)?.state === "history") patch(path, { state: "normal", history: undefined });
    },

    /**
     * Writes the shown version over the file (the backend keeps what it replaces as a new version). A clean tab takes the
     * restored text. A tab with unsaved edits keeps them: they stay unsaved, on top of the new base hash, and their draft goes again.
     */
    restoreVersion: async (path): Promise<SaveResult> => {
      const projectId = get().projectId;
      const tab = tabOf(path);
      const shown = tab?.history;
      if (!projectId || !shown || tab?.state !== "history") return "saved";
      refuseWhileDown();
      const at = () => pathOf(tab.id) ?? path;
      const release = await hold([path]);
      try {
        await sender()?.discard(at()); // the restore clears the stored draft; a draft sent now would be stale
        const t = tabOf(at());
        if (!t || t.state !== "history" || t.history?.entryId !== shown.entryId) {
          requeue(at());
          return "saved";
        }
        let r: { hash: string };
        try {
          r = await api.post<{ hash: string }>(`/projects/${projectId}/history/${shown.entryId}/restore`, { base_hash: t.baseHash });
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          requeue(at());
          if (e instanceof ApiError && e.code === "conflict") {
            patch(at(), { state: "conflict", history: undefined, draftAt: null });
            return "conflict";
          }
          throw e;
        }
        if (get().projectId === projectId) {
          patch(
            at(),
            t.unsaved
              ? { state: "normal", history: undefined, baseHash: r.hash, diskChanged: false }
              : {
                  state: "normal",
                  history: undefined,
                  text: shown.text,
                  baseHash: r.hash,
                  encoding: shown.encoding,
                  eol: shown.eol,
                  diskChanged: false,
                  draftAt: null,
                },
          );
          requeue(at());
        }
        return "saved";
      } finally {
        release();
      }
    },
  };
}
