import { selectControl, settingItem, type Section } from "../SettingRow";

const ZOOMS = [
  { value: "fit-width", label: "Fit width" },
  { value: "fit-page", label: "Fit page" },
  ...[50, 75, 100, 125, 150, 200].map((v) => ({ value: v, label: `${v}\u00a0%` })),
];

export const previewSection: Section = {
  id: "preview",
  title: "Preview",
  items: [
    settingItem({
      setting: "preview.default_zoom",
      label: "Default zoom",
      help: "How a PDF opens in the preview.",
      format: (v) => ZOOMS.find((z) => z.value === v)?.label ?? `${String(v)}\u00a0%`,
      control: selectControl(ZOOMS),
    }),
  ],
};
