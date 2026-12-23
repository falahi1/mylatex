import { api, ApiError } from "../api/client";
import type { EditorCtx, EditorStore, Tab } from "./editor";
import { bodyOf, dropDraft, nameOf, refuseWhileDown, samePath, settled, why } from "./editorShared";

interface SaveAllOut {
  saved: { path: string; hash: string }[];
  conflict: { path: string } | null;
}

/** Ctrl+S and Save all: one save per path at a time, each with the hash the last one returned. */
export function saveActions({ get, set, tabOf, patch, sender, closed, requeue, hold }: EditorCtx): Pick<EditorStore, "save" | "saveAll"> {
  /** `t` was written as it was sent, and its file is at `path` now. Edits made since stay unsaved. */
  function written(projectId: string, path: string, t: Tab, hash: string) {
    const change = (cur: Tab) => ({ baseHash: hash, unsaved: cur.text !== t.text, diskChanged: false });
    patch(path, change);
    const kept = closed().get(path); // a closed tab's copy, or one closed during the save
    if (kept) closed().set(path, { ...kept, ...change(kept) });
    // The backend cleared the draft of the path it was sent; a move may have taken that draft along first.
    if (path !== t.path && !(tabOf(path) ?? kept)?.unsaved) void dropDraft(projectId, path);
  }

  return {
    save: async (path) => {
      const projectId = get().projectId;
      let t = tabOf(path);
      if (!projectId || !t) return "saved";
      if (!settled(t)) return "conflict"; // the conflict or deleted view decides; nothing is written
      refuseWhileDown();
      const { now, release } = await hold([path]);
      try {
        await sender()?.discard(now(path));
        t = tabOf(now(path));
        if (!t || !t.unsaved || !settled(t)) {
          requeue(now(path)); // closed, saved or out of the normal state meanwhile: the dropped draft goes again
          return t && !settled(t) ? "conflict" : "saved";
        }
        let r: { hash: string };
        try {
          r = await api.put<{ hash: string }>(`/projects/${projectId}/file`, bodyOf(t));
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          const at = now(path);
          if (e instanceof ApiError && e.code === "conflict") {
            // It moved before the request came, so the old path had no such file: saved where it is now (after the release).
            if (at !== t.path) return get().save(at);
            patch(at, { state: "conflict", draftAt: null });
            requeue(at);
            return "conflict";
          }
          requeue(at);
          set({ error: `Couldn't save ${nameOf(at)}: ${why(e)}. Your text is kept as a draft.` });
          throw e;
        }
        // The backend cleared the draft; edits made during the save stay unsaved and their draft follows.
        if (get().projectId === projectId) written(projectId, now(path), t, r.hash);
        return "saved";
      } finally {
        release();
      }
    },

    saveAll: async () => {
      const projectId = get().projectId;
      // Closed tabs with unsaved edits are saved too, from their kept copies.
      const keptDirty = [...closed().values()].filter((t) => t.unsaved && !tabOf(t.path));
      const dirty = [...get().tabs.filter((t) => t.unsaved), ...keptDirty];
      if (!projectId || dirty.length === 0) return "saved";
      if (dirty.some((t) => !settled(t))) return "conflict";
      refuseWhileDown();
      const paths = dirty.map((t) => t.path);
      const { now, release } = await hold(paths);
      try {
        await Promise.all(paths.map((p) => sender()?.discard(now(p))));
        // Each with the path it had at the start: `t.path` is the one sent, `now(p)` where the file is.
        const files = paths.flatMap((p) => {
          const t = tabOf(now(p)) ?? closed().get(now(p));
          return t?.unsaved ? [{ p, t }] : [];
        });
        for (const p of paths) if (!files.some((f) => f.p === p)) requeue(now(p)); // saved or discarded meanwhile
        if (files.some((f) => !settled(f.t))) {
          files.forEach((f) => requeue(now(f.p)));
          return "conflict";
        }
        if (files.length === 0) return "saved";
        let r: SaveAllOut;
        try {
          r = await api.post<SaveAllOut>(`/projects/${projectId}/files/save-all`, { files: files.map((f) => bodyOf(f.t)) });
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          paths.forEach((p) => requeue(now(p)));
          // A file OneDrive couldn't fetch is named, since "it" has no file to refer to otherwise.
          const cloud = e instanceof ApiError && e.code === "cloud_file_unavailable" ? (e.detail as { path?: string } | null)?.path : undefined;
          set({ error: `Couldn't save${cloud ? ` ${nameOf(cloud)}` : ""}: ${why(e)}. Your text is kept as drafts.` });
          throw e;
        }
        if (get().projectId !== projectId) return r.conflict ? "conflict" : "saved";
        for (const { p, t } of files) {
          const hit = r.saved.find((x) => samePath(x.path, t.path));
          if (hit) written(projectId, now(p), t, hit.hash);
          else requeue(now(p));
        }
        if (r.conflict) {
          const refused = r.conflict.path;
          const file = files.find((f) => samePath(f.t.path, refused));
          const path = file ? now(file.p) : refused;
          // As in save: it moved before the request came. What isn't saved yet goes again.
          if (file && path !== file.t.path) return get().saveAll();
          const kept = closed().get(path);
          if (!tabOf(path) && kept) {
            // A closed tab: it reopens in the conflict view.
            closed().set(path, { ...kept, state: "conflict", draftAt: null });
            void get().open(path);
          } else patch(path, { state: "conflict", draftAt: null });
        }
        return r.conflict ? "conflict" : "saved";
      } finally {
        release();
      }
    },
  };
}
