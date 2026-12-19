import { api, ApiError } from "../api/client";
import type { ReverseOut } from "../api/types";
import { pathKey, useProblemsUi } from "../problems";
import { notify } from "../screens/Notices";
import { useEditor } from "../stores/editor";

const baseName = (path: string) => path.replaceAll("\\", "/").split("/").pop() ?? path;

/** The notice for a failed SyncTeX request (either direction), or null when the error is not one of SyncTeX's. */
export function syncErrorNotice(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  if (e.code === "no_synctex") return "Compile again to jump between the source and the PDF.";
  if (e.code === "not_in_pdf") return "No source line for this spot.";
  return null;
}

let latest = 0;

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
