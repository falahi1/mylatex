import { useCallback } from "react";
import { useSettings } from "../../stores/settings";

export const ENGINES = [
  { id: "pdflatex", label: "pdfLaTeX" },
  { id: "xelatex", label: "XeLaTeX" },
  { id: "lualatex", label: "LuaLaTeX" },
] as const;

export type EngineId = (typeof ENGINES)[number]["id"];

const KEY = "compile.default_engine";

/** The project's engine (`compile.default_engine`, resolved for the project) and a setter that patches it. */
export function useEngine(projectId: string) {
  const value = useSettings((s) => (s.project?.id === projectId ? s.project.values?.[KEY]?.value : undefined));
  const engine: EngineId = ENGINES.find((e) => e.id === value)?.id ?? "pdflatex";
  const choose = useCallback((id: EngineId) => useSettings.getState().patchProject(KEY, id), []);
  return { engine, choose };
}
