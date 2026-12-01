import { api, ApiError } from "../api/client";
import type { EditorCtx, EditorStore, Tab } from "./editor";
import { bodyOf, nameOf, refuseWhileDown, settled, why } from "./editorShared";

interface SaveAllOut {
  saved: { path: string; hash: string }[];
  conflict: { path: string } | null;
}

/** Ctrl+S and Save all: one save per path at a time, each with the hash the last one returned. */
export function saveActions({ get, set, tabOf, patch, sender, closed, requeue, hold }: EditorCtx): Pick<EditorStore, "save" | "saveAll"> {
  return {
    save: async (path) => {
      const projectId = get().projectId;
      let t = tabOf(path);
      if (!projectId || !t) return "saved";
      if (!settled(t)) return "conflict"; // the conflict or deleted view decides; nothing is written
      refuseWhileDown();
      const release = await hold([path]);
      try {
        await sender()?.discard(path);
        t = tabOf(path);
        if (!t || !t.unsaved || !settled(t)) {
          requeue(path); // closed, saved or out of the normal state meanwhile: the dropped draft goes again
          return t && !settled(t) ? "conflict" : "saved";
        }
        const text = t.text;
        let r: { hash: string };
        try {
          r = await api.put<{ hash: string }>(`/projects/${projectId}/file`, bodyOf(t, text));
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          if (e instanceof ApiError && e.code === "conflict") {
            patch(path, { state: "conflict", draftAt: null });
            requeue(path);
            return "conflict";
          }
          requeue(path);
          set({ error: `Couldn't save ${nameOf(path)}: ${why(e)}. Your text is kept as a draft.` });
          throw e;
        }
        // The backend cleared the draft; edits made during the save stay unsaved and their draft follows.
        if (get().projectId === projectId) {
          patch(path, (cur) => ({ baseHash: r.hash, unsaved: cur.text !== text, diskChanged: false }));
          const kept = closed().get(path); // closed during the save
          if (kept) closed().set(path, { ...kept, baseHash: r.hash, unsaved: kept.text !== text, diskChanged: false });
        }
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
      const release = await hold(paths);
      try {
        await Promise.all(paths.map((p) => sender()?.discard(p)));
        const files = paths.map((p) => tabOf(p) ?? closed().get(p)).filter((t): t is Tab => Boolean(t?.unsaved));
        for (const p of paths) if (!files.some((t) => t.path === p)) requeue(p); // saved or discarded meanwhile
        if (files.some((t) => !settled(t))) {
          files.forEach((t) => requeue(t.path));
          return "conflict";
        }
        if (files.length === 0) return "saved";
        const texts = new Map(files.map((t) => [t.path, t.text]));
        let r: SaveAllOut;
        try {
          r = await api.post<SaveAllOut>(`/projects/${projectId}/files/save-all`, { files: files.map((t) => bodyOf(t)) });
        } catch (e) {
          if (get().projectId !== projectId) throw e;
          paths.forEach((p) => requeue(p));
          // A file OneDrive couldn't fetch is named, since "it" has no file to refer to otherwise.
          const cloud = e instanceof ApiError && e.code === "cloud_file_unavailable" ? (e.detail as { path?: string } | null)?.path : undefined;
          set({ error: `Couldn't save${cloud ? ` ${nameOf(cloud)}` : ""}: ${why(e)}. Your text is kept as drafts.` });
          throw e;
        }
        if (get().projectId !== projectId) return r.conflict ? "conflict" : "saved";
        const saved = new Map(r.saved.map((s) => [s.path, s.hash]));
        for (const [path, hash] of saved) {
          patch(path, (cur) => ({ baseHash: hash, unsaved: cur.text !== texts.get(path), diskChanged: false }));
          const kept = closed().get(path); // a closed tab's copy, or one closed during the save
          if (kept) closed().set(path, { ...kept, baseHash: hash, unsaved: kept.text !== texts.get(path), diskChanged: false });
        }
        if (r.conflict) {
          const path = r.conflict.path;
          const kept = closed().get(path);
          if (!tabOf(path) && kept) {
            // A closed tab: it reopens in the conflict view.
            closed().set(path, { ...kept, state: "conflict", draftAt: null });
            void get().open(path);
          } else patch(path, { state: "conflict", draftAt: null });
        }
        for (const t of files) if (!saved.has(t.path)) requeue(t.path);
        return r.conflict ? "conflict" : "saved";
      } finally {
        release();
      }
    },
  };
}
