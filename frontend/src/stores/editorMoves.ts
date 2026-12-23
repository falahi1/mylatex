import { useAgent } from "../agent/store";
import { events } from "../api/events";
import { useEditor, whenSaved } from "./editor";
import { checkDisk } from "./editorDisk";
import { isWithin, samePath } from "./editorShared";

/* Phase 2d, 3.5: files moved in the app, by this window or another, take their open and kept tabs along. */

events.subscribe("files.moved", (e) => {
  const { projectId, retarget } = useEditor.getState();
  if (!projectId || e.project_id !== projectId) return;
  for (const m of e.moves) {
    // Marks there are of a file that was replaced, which the watcher may have told of already.
    useAgent.getState().setOutside(m.to, []);
    retarget(m.from, m.to);
  }
  // The watcher is silent about the lines the move changed, and what it said of a moved file may have come too early or
  // for the old path: the files are read again, once a save that is in flight has its answer.
  for (const { path, state } of useEditor.getState().tabs) {
    const edited = e.edited.some((f) => samePath(path, f.path));
    if (!edited && (state === "history" || !e.moves.some((m) => isWithin(path, m.to)))) continue;
    void whenSaved(path).then(() => checkDisk(projectId, path, true));
  }
});
