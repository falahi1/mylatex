import { api, ApiError } from "../api/client";
import type { ForwardOut, ReverseOut } from "../api/types";
import { pathKey, useProblemsUi } from "../problems";
import { notify } from "../screens/Notices";
import { useEditor } from "../stores/editor";
import type { Viewer } from "./viewer";

const baseName = (path: string) => path.replaceAll("\\", "/").split("/").pop() ?? path;

/** The notice for a failed SyncTeX request, or null when the error is not one of SyncTeX's. */
export function syncErrorNotice(e: unknown, direction: "reverse" | "forward" = "reverse"): string | null {
  if (!(e instanceof ApiError)) return null;
  if (e.code === "no_synctex") return "Compile again to jump between the source and the PDF.";
  if (e.code === "not_in_pdf") return direction === "forward" ? "This line isn't in the PDF." : "No source line for this spot.";
  return null;
}

let latest = 0;
let latestForward = 0; // separate from `latest`: a forward request must not cancel a reverse one, nor the other way round

/** Ctrl+click on a PDF point: opens the source line it comes from, or says why nothing opens. */
export async function toSource(buildId: string, page: number, x: number, y: number): Promise<void> {
  const mine = ++latest; // two quick clicks: only the newer one's answer acts, whichever arrives last
  let r: ReverseOut;
  try {
    r = await api.post<ReverseOut>(`/builds/${buildId}/synctex/reverse`, { page, x, y });
  } catch (e) {
    if (mine !== latest) return;
    const text = syncErrorNotice(e);
    if (text === null) throw e;
    notify({ text });
    return;
  }
  if (mine !== latest) return;
  const name = baseName(r.file);
  if (r.kind === "outside") return notify({ text: `This part of the PDF comes from ${name}, outside the project.` });
  if (r.kind === "generated") {
    const how = name.toLowerCase().endsWith(".bbl") ? "which the build makes from your bibliography" : "which the build makes";
    return notify({ text: `This part of the PDF comes from ${name}, ${how}.` });
  }
  const key = pathKey(r.file);
  const path = useProblemsUi.getState().files.find((f) => pathKey(f) === key);
  if (!path) return notify({ text: `${name} is no longer in the project.` });
  await useEditor.getState().goTo(path, r.line, { flash: true });
}

/** Show in PDF: draws a box round the PDF text of a source line, or says why it cannot. */
export async function toPdf(buildId: string, file: string, line: number, viewer: Viewer): Promise<void> {
  const mine = ++latestForward;
  let r: ForwardOut;
  try {
    r = await api.post<ForwardOut>(`/builds/${buildId}/synctex/forward`, { file, line });
  } catch (e) {
    if (mine !== latestForward) return;
    const text = syncErrorNotice(e, "forward");
    if (text === null) throw e;
    notify({ text });
    return;
  }
  if (mine !== latestForward) return;
  viewer.showBoxes(r.page, r.boxes);
}
