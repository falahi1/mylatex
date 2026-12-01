import { numberControl, settingItem, switchControl, type Section } from "../SettingRow";

export const onOff = (v: unknown) => (v === true ? "On" : "Off");

export const editorSection: Section = {
  id: "editor",
  title: "Editor",
  items: [
    settingItem({
      setting: "editor.tab_width",
      label: "Tab width",
      help: "Spaces that Tab indents by.",
      control: numberControl({ min: 1, max: 8 }),
    }),
    settingItem({ setting: "editor.wrap", label: "Wrap long lines", format: onOff, control: switchControl }),
    settingItem({
      setting: "editor.autosave",
      label: "Save files automatically",
      help: "Off: edits are kept as drafts and written on Ctrl+S or Compile.",
      format: onOff,
      control: switchControl,
      unavailable: true, // Phase 2 (blueprint FR-S2): stored, not acted on yet
    }),
  ],
};
