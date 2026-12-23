import { api, ApiError } from "../api/client";
import type { EditorCtx, EditorStore, Tab } from "./editor";
import { tellRecreated } from "./editorDisk";
import { bodyOf, dropDraft, nameOf, refuseWhileDown, samePath, settled, why } from "./editorShared";

interface SaveAllOut {
  saved: { path: string; hash: string }[];
  conflict: { path: string } | null;
}

/** Ctrl+S and Save all: one save per path at a time, each with the hash the last one returned. */
export function saveActions({ get, set, tabOf, pathOf, patch, sender, closed, requeue, hold }: EditorCtx): Pick<EditorStore, "save" | "saveAll"> {
  /** `t` was written as it was sent: that tab, wherever it is now, is saved. Edits made since stay unsaved. */
  function written(projectId: string, t: Tab, hash: string) {
    const path = pathOf(t.id);
    if (path === undefined) return; // closed with nothing unsaved
    // Recreated at the old path, but its file had moved: the tab is that file's, and its text isn't saved there.
    if (t.recreated && t.baseHash === null && path !== t.path) return tellRecreated(t.path, path);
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
      const { id } = t;
      const at = () => pathOf(id) ?? path;
      const release = await hold([path]);
      try {
        await sender()?.discard(at());
        t = tabOf(at());
        if (!t || !t.unsaved || !settled(t)) {
          requeue(at()); // closed, saved or out of the normal state meanwhile: the dropped draft goes again
          return t && !settled(t) ? "conflict" : "saved";
        }
        let r: { hash: string };
        try {
          r = await api.put<{ hash: string }>(`/projects/${projectId}/file`, bodyOf(t));
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          if (e instanceof ApiError && e.code === "conflict") {
            // It moved before the request came, so the old path had no such file: saved where it is now (after the release).
            if (at() !== t.path) return get().save(at());
            patch(at(), { state: "conflict", draftAt: null });
            requeue(at());
            return "conflict";
          }
          requeue(at());
          set({ error: `Couldn't save ${nameOf(at())}: ${why(e)}. Your text is kept as a draft.` });
          throw e;
        }
        // The backend cleared the draft; edits made during the save stay unsaved and their draft follows.
        if (get().projectId === projectId) written(projectId, t, r.hash);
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
      const at = (t: Tab) => pathOf(t.id) ?? t.path;
      const release = await hold(dirty.map((t) => t.path));
      try {
        await Promise.all(dirty.map((t) => sender()?.discard(at(t))));
        // As they are sent: `t.path` is the path sent, `at(t)` where the tab is.
        const files = dirty.map((t) => tabOf(at(t)) ?? closed().get(at(t))).filter((t): t is Tab => Boolean(t?.unsaved));
        for (const t of dirty) if (!files.some((f) => f.id === t.id)) requeue(at(t)); // saved or discarded meanwhile
        if (files.some((t) => !settled(t))) {
          files.forEach((t) => requeue(at(t)));
          return "conflict";
        }
        if (files.length === 0) return "saved";
        let r: SaveAllOut;
        try {
          r = await api.post<SaveAllOut>(`/projects/${projectId}/files/save-all`, { files: files.map((t) => bodyOf(t)) });
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          dirty.forEach((t) => requeue(at(t)));
          // A file OneDrive couldn't fetch is named, since "it" has no file to refer to otherwise.
          const cloud = e instanceof ApiError && e.code === "cloud_file_unavailable" ? (e.detail as { path?: string } | null)?.path : undefined;
          set({ error: `Couldn't save${cloud ? ` ${nameOf(cloud)}` : ""}: ${why(e)}. Your text is kept as drafts.` });
          throw e;
        }
        if (get().projectId !== projectId) return r.conflict ? "conflict" : "saved";
        for (const t of files) {
          const hit = r.saved.find((x) => samePath(x.path, t.path));
          if (hit) written(projectId, t, hit.hash);
          else requeue(at(t));
        }
        if (r.conflict) {
          const refused = r.conflict.path;
          const file = files.find((t) => samePath(t.path, refused));
          const path = file ? at(file) : refused;
          // As in save: it moved before the request came. What isn't saved yet goes again.
          if (file && path !== file.path) return get().saveAll();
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
