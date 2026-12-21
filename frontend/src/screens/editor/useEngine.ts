import { useSelection } from "../../stores/projects";
import { useSettings } from "../../stores/settings";

export const ENGINES = [
  { id: "pdflatex", label: "pdfLaTeX" },
  { id: "xelatex", label: "XeLaTeX" },
  { id: "lualatex", label: "LuaLaTeX" },
] as const;

export type EngineId = (typeof ENGINES)[number]["id"];

export const engineLabelOf = (id: string) => ENGINES.find((e) => e.id === id)?.label ?? id;

/**
 * The engine the selected profile resolves to (Automatic applied by the backend). With no main file selected,
 * the project's `compile.default_engine`, which an Automatic profile would use.
 */
export function useEngine(projectId: string): { engine: EngineId } {
  const { profile } = useSelection(projectId);
  const fallback = useSettings((s) =>
    s.project?.id === projectId ? s.project.values?.["compile.default_engine"]?.value : undefined,
  );
  const value = profile?.resolved_engine ?? fallback;
  return { engine: ENGINES.find((e) => e.id === value)?.id ?? "pdflatex" };
}
