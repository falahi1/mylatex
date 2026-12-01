import { EditorView } from "@codemirror/view";
import { windowId } from "../agent/requests";

export const textFile = (path: string, content: string, hash = "h1") => ({ path, content, hash, encoding: "utf-8", eol: "lf", warnings: [] });

/** The routes an editor with the agent bridge asks for, with main.tex holding `main`. */
export function agentRoutes(main = "a\nb\nc\n", extra: Record<string, unknown> = {}) {
  return {
    "GET /projects/p1/file?path=main.tex": textFile("main.tex", main),
    "PUT /projects/p1/draft": undefined,
    "GET /agent-ui/p1/changes": [],
    [`POST /agent-ui/windows/${windowId()}/active`]: undefined,
    [`DELETE /agent-ui/windows/${windowId()}?project_id=p1`]: undefined,
    "POST /agent-ui/requests/r1/answer": undefined,
    "POST /agent-ui/requests/r2/answer": undefined,
    ...extra,
  };
}

/** agent.edit_request for this window, as the backend sends it. */
export const editRequest = (over: Record<string, unknown> = {}) => ({
  request_id: "r1",
  window_ids: [windowId()],
  project_id: "p1",
  path: "main.tex",
  old: "b\n",
  new: "B1\nB2\n",
  change_id: "c1",
  label: "Claude",
  colour: "agent-claude",
  reason: "split b",
  ...over,
});

export const editorView = () => EditorView.findFromDOM(document.querySelector("#editor-panel .cm-editor") as HTMLElement)!;
