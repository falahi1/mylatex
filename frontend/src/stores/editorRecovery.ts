import { api, ApiError } from "../api/client";
import type { DraftCheck } from "../api/types";
import type { DraftOut, EditorCtx, EditorStore, Tab, TextFileOut } from "./editor";
import { followMoves } from "./editor";
import { newTabId, query } from "./editorShared";

/* Spec 9: tabs that come back from drafts, and the choices of the conflict, deleted-file and unchecked views. */

const START = { cursor: { line: 1, column: 1 }, scrollTop: 0, diskChanged: false };
const isNotFound = (e: unknown) => e instanceof ApiError && e.code === "not_found";

/**
 * A tab for a file read from disk. With a stored draft it comes back unsaved, or as a conflict when the file
 * changed since the draft's base. "unchecked": the drafts couldn't be read, so editing waits (spec 9, no silent overwrite).
 */
export function tabFromFile(f: TextFileOut, d?: DraftOut | "unchecked"): Tab {
  const draft = d === "unchecked" ? undefined : d;
  return {
    ...START,
    id: newTabId(),
    path: f.path,
    text: draft ? draft.content : f.content,
    baseHash: draft ? draft.base_hash : f.hash,
    encoding: f.encoding,
    eol: f.eol,
    unsaved: Boolean(draft),
    state: d === "unchecked" ? "unchecked" : draft && draft.base_hash !== f.hash ? "conflict" : "normal",
    draftAt: draft?.saved_at ?? null,
  };
}

/** A tab for a draft the backend's drafts check kept: restore, conflict or file_deleted. */
export function tabFromCheck(c: DraftCheck): Tab {
  return {
    ...START,
    id: newTabId(),
    path: c.path,
    text: c.content,
    baseHash: c.base_hash,
    encoding: c.encoding,
    eol: c.eol,
    unsaved: true,
    state: c.action === "conflict" ? "conflict" : c.action === "file_deleted" ? "deleted" : "normal",
    draftAt: c.saved_at,
  };
}

type RecoveryActions = Pick<
  EditorStore,
  "loadTab" | "recheck" | "restoreTabs" | "keepMine" | "takeFile" | "saveCopy" | "recreate" | "discardDraft" | "markDeleted"
>;

export function recoveryActions({ get, set, tabOf, pathOf, patch, sender, closed, requeue }: EditorCtx): RecoveryActions {
  const fileUrl = (projectId: string, path: string) => `/projects/${projectId}/file?path=${query(path)}`;
  const draftUrl = (projectId: string, path: string) => `/projects/${projectId}/draft?path=${query(path)}`;

  /** The file and the project's drafts; a draft whose text is the file's is deleted, and the tab opens clean. */
  async function fromDisk(projectId: string, path: string, drafts: Promise<DraftOut[] | null>): Promise<Tab> {
    const [f, list] = await Promise.all([api.get<TextFileOut>(fileUrl(projectId, path)), drafts]);
    if (list === null) return tabFromFile(f, "unchecked");
    const d = list.find((x) => x.path === f.path);
    if (d && d.content === f.content) {
      void api.del(draftUrl(projectId, f.path)).catch(() => {});
      return tabFromFile(f);
    }
    return tabFromFile(f, d);
  }

  return {
    loadTab: async (projectId, path) => {
      const kept = closed().get(path);
      if (kept?.unsaved) {
        // Closed with unsaved edits: it comes back as it was, unless the file changed or went meanwhile.
        let f: TextFileOut | null;
        try {
          f = await api.get<TextFileOut>(fileUrl(projectId, path));
        } catch (e) {
          if (!isNotFound(e)) throw e;
          f = null;
        }
        const state = f === null ? "deleted" : f.hash !== kept.baseHash || kept.state === "conflict" ? "conflict" : "normal";
        return { ...kept, scrollTop: 0, state };
      }
      return fromDisk(projectId, path, api.get<DraftOut[]>(`/projects/${projectId}/drafts`).catch(() => null));
    },

    recheck: async (path) => {
      const projectId = get().projectId;
      const t = tabOf(path);
      if (!projectId || t?.state !== "unchecked") return;
      const moves = followMoves();
      const drafts = await api.get<DraftOut[]>(`/projects/${projectId}/drafts`);
      let next: Tab | null;
      try {
        next = await fromDisk(projectId, path, Promise.resolve(drafts));
      } catch (e) {
        if (!isNotFound(e)) throw e;
        next = null; // the file has gone
      }
      if (get().projectId === projectId && moves.any()) return get().recheck(pathOf(t.id) ?? path); // what was read may be old
      if (get().projectId !== projectId || tabOf(path)?.state !== "unchecked") return;
      if (next) return patch(path, { ...next, id: t.id, cursor: t.cursor, scrollTop: t.scrollTop });
      const d = drafts.find((x) => x.path === path);
      // Gone with a draft: the deleted view offers Recreate. Gone without one: nothing to keep, so the tab closes.
      if (d) patch(path, { text: d.content, baseHash: d.base_hash, unsaved: true, state: "deleted", draftAt: d.saved_at ?? null });
      else get().close(path);
    },

    restoreTabs: (projectId, tabs, active) => {
      if (get().projectId !== projectId) return;
      const fresh = tabs.filter((t, i) => !tabOf(t.path) && tabs.findIndex((x) => x.path === t.path) === i);
      for (const t of fresh) closed().delete(t.path);
      set((s) => ({ tabs: [...s.tabs, ...fresh] }));
      const target = active && tabOf(active) ? active : (get().active ?? get().tabs[0]?.path ?? null);
      if (target) get().activate(target);
    },

    keepMine: (path, diskHash) => {
      const t = tabOf(path);
      if (!t || t.state !== "conflict") return;
      patch(path, { baseHash: diskHash, unsaved: true, state: "normal", diskChanged: false, draftAt: null });
      sender()?.edited(path, t.text); // the stored draft takes the new base hash
    },

    takeFile: async (path) => {
      const projectId = get().projectId;
      const t = tabOf(path);
      if (!projectId || !t) return;
      const moves = followMoves();
      const f = await api.get<TextFileOut>(fileUrl(projectId, path)); // nothing changes if the file can't be read
      await sender()?.discard(path);
      try {
        await api.del(draftUrl(projectId, path));
      } catch (e) {
        requeue(path);
        throw e;
      }
      if (get().projectId !== projectId) return;
      if (moves.any()) {
        // What was read may be old: read again, and the draft is kept until that has worked.
        const at = pathOf(t.id) ?? path;
        requeue(at);
        return get().takeFile(at);
      }
      closed().delete(path);
      patch(path, {
        text: f.content,
        baseHash: f.hash,
        encoding: f.encoding,
        eol: f.eol,
        unsaved: false,
        diskChanged: false,
        state: "normal",
        draftAt: null,
      });
    },

    saveCopy: async (path, newPath) => {
      const projectId = get().projectId;
      const t = tabOf(path);
      if (!projectId || !t) return;
      // base_hash null: the copy must be a new file, so an existing one is never replaced.
      await api.put(`/projects/${projectId}/file`, { path: newPath, content: t.text, base_hash: null, encoding: t.encoding, eol: t.eol });
    },

    recreate: async (path) => {
      const t = tabOf(path);
      if (!t || t.state !== "deleted") return "saved";
      const at = () => pathOf(t.id) ?? path;
      patch(path, { state: "normal", baseHash: null, unsaved: true, diskChanged: false, recreated: { path, baseHash: t.baseHash } });
      try {
        const r = await get().save(path);
        if (r === "saved") patch(at(), { draftAt: null });
        return r;
      } catch (e) {
        // Moved meanwhile: it isn't deleted, and has its hash back (retarget).
        if (at() === path) patch(path, { state: "deleted", baseHash: t.baseHash, recreated: undefined });
        throw e;
      }
    },

    discardDraft: async (path) => {
      const projectId = get().projectId;
      if (!projectId || !tabOf(path)) return;
      await sender()?.discard(path);
      try {
        await api.del(draftUrl(projectId, path));
      } catch (e) {
        requeue(path);
        throw e;
      }
      if (get().projectId !== projectId) return;
      patch(path, { unsaved: false });
      get().close(path);
      closed().delete(path);
    },

    markDeleted: (path) => patch(path, { state: "deleted" }),
  };
}
