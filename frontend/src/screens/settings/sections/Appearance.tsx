import { useMemo, useRef, useState } from "react";
import { FONT_CHOICES } from "../../../theme/fonts";
import { BUNDLED_FONTS, isFontAvailable } from "../fontCheck";
import { numberControl, selectControl, settingItem, type ControlProps, type Section } from "../SettingRow";
import styles from "../Settings.module.css";

const OTHER = "\u0000other";
const DEFAULT_FONT = { ui: "IBM Plex Sans", code: "IBM Plex Mono" } as const;

const THEMES = [
  { value: "system", label: "Match Windows" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];
const SCALES = [90, 100, 110, 120, 130, 140, 150].map((v) => ({ value: v, label: `${v}\u00a0%` }));

const installed = (name: string) => BUNDLED_FONTS.has(name) || isFontAvailable(name);

/**
 * A font from the spec's list, or "Other installed font…" with a name. A font Windows doesn't have is not stored:
 * the field says so, and the font in use stays (spec 4.3).
 */
function fontControl(kind: "ui" | "code") {
  return function FontControl(c: ControlProps) {
    const current = typeof c.value === "string" ? c.value : DEFAULT_FONT[kind];
    const listed = FONT_CHOICES[kind].includes(current);
    const [other, setOther] = useState(!listed);
    const [name, setName] = useState(listed ? "" : current);
    const [refused, setRefused] = useState<string | null>(null);
    const nameField = useRef<HTMLInputElement>(null);
    const missing = useMemo(() => !installed(current), [current]);
    const inUse = missing ? DEFAULT_FONT[kind] : current;

    function choose(font: string) {
      const wanted = font.trim();
      if (!wanted || wanted === current) return;
      if (!installed(wanted)) {
        setRefused(wanted);
        return;
      }
      setRefused(null);
      c.onChange(wanted);
    }

    const note = refused
      ? `“${refused}” isn't installed on this computer, so ${inUse} stays.`
      : missing
        ? `“${current}” isn't installed on this computer, so ${DEFAULT_FONT[kind]} is used.`
        : null;

    return (
      <span className={styles.font}>
        <select
          id={c.id}
          className={styles.select}
          value={other ? OTHER : current}
          disabled={c.disabled}
          onChange={(e) => {
            if (e.target.value === OTHER) {
              setOther(true);
              requestAnimationFrame(() => nameField.current?.focus());
            } else {
              setOther(false);
              choose(e.target.value);
            }
          }}
        >
          {FONT_CHOICES[kind].map((f) => (
            <option key={f} value={f}>
              {f}
            </option>
          ))}
          <option value={OTHER}>Other installed font…</option>
        </select>
        {other && (
          <input
            ref={nameField}
            type="text"
            className={styles.text}
            aria-label={`${c.label} name`}
            placeholder="Font name, as Windows lists it…"
            spellCheck={false}
            autoComplete="off"
            value={name}
            disabled={c.disabled}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => choose(name)}
            onKeyDown={(e) => e.key === "Enter" && choose(name)}
          />
        )}
        {note && (
          <span className={styles.note} role="status">
            {note}
          </span>
        )}
      </span>
    );
  };
}

const uiFont = fontControl("ui");
const codeFont = fontControl("code");
const codeSize = numberControl({ min: 8, max: 40, unit: "px" });
const themeSelect = selectControl(THEMES);
const scaleSelect = selectControl(SCALES);

function LivePreview() {
  return (
    <div role="group" aria-label="Live preview" className={styles.preview}>
      <p className={styles.previewUi}>Compile builds the main file, whichever tab is active.</p>
      <pre className={styles.previewCode} translate="no">
        {"\\section{Results}\n% The measured values agree with the model.\n$E = mc^2$"}
      </pre>
    </div>
  );
}

export const appearanceSection: Section = {
  id: "appearance",
  title: "Appearance",
  items: [
    settingItem({
      setting: "editor.theme",
      label: "Theme",
      format: (v) => THEMES.find((t) => t.value === v)?.label ?? String(v),
      control: themeSelect,
    }),
    settingItem({ setting: "ui.font", label: "Interface font", control: uiFont }),
    settingItem({
      setting: "ui.scale",
      label: "Interface size",
      help: "Ctrl +, Ctrl − and Ctrl 0 change it too.",
      format: (v) => `${String(v)}\u00a0%`,
      control: scaleSelect,
    }),
    settingItem({ setting: "editor.font", label: "Code font", control: codeFont }),
    settingItem({
      setting: "editor.font_size",
      label: "Code size",
      help: "Ctrl + mouse wheel in the editor changes it too.",
      format: (v) => `${String(v)}\u00a0px`,
      control: codeSize,
    }),
    { label: "Live preview", render: () => <LivePreview /> },
  ],
};
