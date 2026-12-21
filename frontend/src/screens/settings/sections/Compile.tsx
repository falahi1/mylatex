import { ENGINES } from "../../editor/useEngine";
import { numberControl, selectControl, settingItem, switchControl, type Section } from "../SettingRow";
import { onOff } from "./Editor";

export const engineSelect = selectControl(ENGINES.map((e) => ({ value: e.id, label: e.label })));
export const engineLabel = (v: unknown) => ENGINES.find((e) => e.id === v)?.label ?? String(v);

export const compileSection: Section = {
  id: "compile",
  title: "Compile",
  items: [
    // This project scope shows the engine under This project, with its `% !TEX program` note.
    settingItem({
      setting: "compile.default_engine",
      label: "Engine for Automatic profiles",
      help: "A build profile whose engine is Automatic uses this, unless the main file has a % !TEX program line.",
      format: engineLabel,
      control: engineSelect,
      scope: "all",
    }),
    settingItem({
      setting: "compile.timeout_s",
      label: "Time limit",
      help: "A build that runs longer is stopped.",
      format: (v) => `${String(v)}\u00a0s`,
      control: numberControl({ min: 10, max: 3600, unit: "s" }),
    }),
    settingItem({
      setting: "compile.memory_mb",
      label: "Memory limit",
      help: "A build that uses more memory is stopped.",
      format: (v) => `${String(v)}\u00a0MB`,
      control: numberControl({ min: 1024, max: 65536, unit: "MB" }),
    }),
    // Phase 2 (blueprint FR-S2): stored, not acted on yet.
    settingItem({
      setting: "compile.auto_compile",
      label: "Compile automatically",
      format: onOff,
      control: switchControl,
      unavailable: true,
    }),
  ],
};
