import { create } from "zustand";
import { api } from "../api/client";
import { events } from "../api/events";
import type { SettingValue } from "../api/types";
import { applyAppearance, type Appearance } from "../theme/appearance";

type Values = Record<string, SettingValue>;

interface SettingsStore {
  /** GET /settings: the values for all projects. */
  values: Values;
  /** The open project's resolved values (GET /projects/{id}/settings); `values` is null until they have loaded. */
  project: { id: string; values: Values | null } | null;
  load: () => Promise<void>;
  patch: (key: string, value: unknown) => Promise<void>;
  loadProject: (id: string) => Promise<void>;
  /** Forgets the project's values, if `id` is still the one held. */
  leaveProject: (id: string) => void;
  /** PATCH /projects/{id}/settings for the held project; null removes its own value. */
  patchProject: (key: string, value: unknown) => Promise<void>;
}

/** The values in force in this window: the open project's own values over the global ones. */
export function effectiveValues(s: Pick<SettingsStore, "values" | "project">): Values {
  const own = s.project?.values;
  if (!own) return s.values;
  const out = { ...s.values };
  for (const [key, v] of Object.entries(own)) if (v.source === "project") out[key] = v;
  return out;
}

/** The value of `key` in force in this window (see effectiveValues). */
export function effectiveValue(key: string): unknown {
  return effectiveValues(useSettings.getState())[key]?.value;
}

function appearanceOf(v: Values): Appearance | null {
  const get = <T,>(key: string) => v[key]?.value as T | undefined;
  const theme = get<Appearance["theme"]>("editor.theme");
  const uiFont = get<string>("ui.font");
  const uiScale = get<number>("ui.scale");
  const codeFont = get<string>("editor.font");
  const codeSize = get<number>("editor.font_size");
  if (theme === undefined || uiFont === undefined || uiScale === undefined || codeFont === undefined || codeSize === undefined) {
    return null;
  }
  return { theme, uiFont, uiScale, codeFont, codeSize };
}

export const useSettings = create<SettingsStore>((set, get) => {
  function apply() {
    const a = appearanceOf(effectiveValues(get()));
    if (a) applyAppearance(a);
  }
  function accept(values: Values) {
    set({ values });
    apply();
  }
  function acceptProject(id: string, values: Values) {
    if (get().project?.id !== id) return; // the window has left the project meanwhile
    set({ project: { id, values } });
    apply();
  }
  return {
    values: {},
    project: null,
    load: async () => {
      accept(await api.get<Values>("/settings"));
    },
    patch: async (key, value) => {
      accept(await api.patch<Values>("/settings", { [key]: value }));
    },
    loadProject: async (id) => {
      if (get().project?.id !== id) set({ project: { id, values: null } });
      acceptProject(id, await api.get<Values>(`/projects/${id}/settings`));
    },
    leaveProject: (id) => {
      if (get().project?.id !== id) return;
      set({ project: null });
      apply();
    },
    patchProject: async (key, value) => {
      const id = get().project?.id;
      if (!id) throw new Error("No project is open.");
      acceptProject(id, await api.patch<Values>(`/projects/${id}/settings`, { [key]: value }));
    },
  };
});

// A global change also changes what the project inherits; another project's change doesn't concern this window.
events.subscribe("settings.changed", ({ project_id }) => {
  const { load, loadProject, project } = useSettings.getState();
  void load().catch(() => {});
  if (project && (project_id === null || project_id === project.id)) void loadProject(project.id).catch(() => {});
});
