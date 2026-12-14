import { createContext, useContext, useEffect, useId, useRef, useState, type ComponentType, type ReactNode, type RefObject } from "react";
import { ApiError } from "../../api/client";
import { useSettings } from "../../stores/settings";
import styles from "./Settings.module.css";

export type SettingsScope = "all" | "project";
export type SectionId = "project" | "appearance" | "general" | "editor" | "compile" | "preview" | "tex" | "about";

/** One thing on the Settings screen: a setting row, or another block (the TeX tools, the log). */
export interface Item {
  /** The row's name; search matches it and `terms`. */
  label: string;
  /** More words search matches: a setting's help text. */
  terms?: string;
  /** The setting it edits. In This project scope, only one a project may override shows. */
  setting?: string;
  /** The scope that shows it: "all" (default without a setting), "project", or "both" (default with a setting). */
  scope?: SettingsScope | "both";
  render: () => ReactNode;
}

export interface Section {
  id: SectionId;
  title: string;
  items: Item[];
}

export const ScopeContext = createContext<SettingsScope>("all");

export function messageOf(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong.";
}

/** What a control gets: the value to show, whether it may change it, and where a change goes. */
export interface ControlProps {
  id: string;
  labelId: string;
  label: string;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
  /** A value the control itself refuses (out of range), said under the row; null once the field is right again. */
  onInvalid: (message: string | null) => void;
  /** The error under the row, while there is one: the field keeps what was typed and points to it. */
  errorId?: string;
}

interface RowProps {
  label: string;
  help?: string;
  children: (ids: { id: string; labelId: string; errorId?: string }) => ReactNode;
  /** Right-hand side: where the value comes from, and its action. */
  source?: ReactNode;
  error?: string | null;
  setting?: string;
  /** No single control to label (a table, buttons): the label is plain text naming the group. */
  plain?: boolean;
  /** A second line under the help, e.g. "Not available yet." */
  note?: string;
  rowRef?: RefObject<HTMLDivElement | null>;
}

/** The layout every row shares: label and help, the control, the source. */
export function Row({ label, help, children, source, error, setting, plain = false, note, rowRef }: RowProps) {
  const id = useId();
  const labelId = `${id}-label`;
  const helpId = `${id}-help`;
  const errorId = error ? `${id}-error` : undefined;
  return (
    <div ref={rowRef} role="group" aria-labelledby={labelId} aria-describedby={help ? helpId : undefined} className={styles.row} data-setting={setting}>
      <div className={styles.what}>
        {plain ? (
          <span id={labelId} className={styles.label}>
            {label}
          </span>
        ) : (
          <label id={labelId} htmlFor={id} className={styles.label}>
            {label}
          </label>
        )}
        {help && (
          <p id={helpId} className={styles.help}>
            {help}
          </p>
        )}
        {note && <p className={styles.help}>{note}</p>}
      </div>
      <div className={styles.control}>{children({ id, labelId, errorId })}</div>
      {source !== undefined && <div className={styles.source}>{source}</div>}
      {error && (
        <p id={errorId} className={styles.error} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

interface SettingRowProps {
  setting: string;
  label: string;
  help?: string;
  /** How a value reads in "All projects: …" and "Reset to …". */
  format?: (value: unknown) => string;
  control: ComponentType<ControlProps>;
  /** After a change was stored, e.g. to check TeX again. */
  onStored?: () => void;
  /** Shown with its source but not changeable: the app doesn't act on it yet. */
  unavailable?: boolean;
  /** A second line under the help, e.g. why the default is what it is. */
  note?: string;
  /** What Override stores when the value for all projects is empty (null can't be stored: it clears the override). */
  overrideWith?: () => unknown;
}

/**
 * A setting with its source (spec 11): Default; Changed with Reset; or, in This project scope, This project with
 * "Reset to <value>", or "All projects: <value>" with Override.
 */
export function SettingRow({ setting, label, help, format = String, control: Control, onStored, unavailable = false, note, overrideWith }: SettingRowProps) {
  const scope = useContext(ScopeContext);
  const global = useSettings((s) => s.values[setting]);
  const own = useSettings((s) => s.project?.values?.[setting]);
  /** The store's refusal, set by run; the control's own message is kept apart so leaving an unchanged field can't clear it. */
  const [error, setError] = useState<string | null>(null);
  const [invalid, setInvalid] = useState<string | null>(null);
  const row = useRef<HTMLDivElement>(null);
  /** A Reset was pressed: its button goes once the value is reset, and the focus must not fall to the page. */
  const resetting = useRef(false);
  /** Counts Resets: the control starts again from the stored value, dropping a refused value still in the field. */
  const [resets, setResets] = useState(0);

  /** The value the backend last refused; leaving the field doesn't send it again (e.g. on the way to Reset). */
  const refused = useRef<{ value: unknown } | null>(null);

  function run(work: Promise<unknown>, value?: unknown) {
    setError(null);
    setInvalid(null);
    refused.current = null;
    work
      .then(() => onStored?.())
      .catch((e) => {
        setError(messageOf(e));
        if (value !== undefined) refused.current = { value };
      });
  }
  const store = (send: (v: unknown) => Promise<unknown>) => (v: unknown) => {
    if (refused.current && Object.is(refused.current.value, v)) return;
    run(send(v), v);
  };
  function reset(work: Promise<unknown>) {
    resetting.current = true;
    setResets((n) => n + 1);
    run(work.finally(() => setTimeout(() => (resetting.current = false))));
  }

  // After a Reset, the setting's control has the focus (or, when it can't be changed here, the row's action).
  useEffect(() => {
    const el = row.current;
    if (!resetting.current || !el || (document.activeElement && document.activeElement !== document.body)) return;
    resetting.current = false;
    const control = document.getElementById(el.querySelector("label")?.htmlFor ?? "");
    const enabled = (e: Element | null) => e instanceof HTMLElement && !(e as HTMLButtonElement).disabled;
    const target = enabled(control) ? control : [...el.querySelectorAll("button")].find((b) => enabled(b) && b !== control);
    target?.focus();
  });
  const { patch, patchProject } = useSettings.getState();

  let value = global?.value;
  let badge: ReactNode;
  let action: ReactNode = null;
  let disabled = false;
  let change = store((v) => patch(setting, v));
  if (scope === "project") {
    // Not overridden, the project has the value for all projects: read it there, it is never stale.
    const overridden = own?.source === "project";
    if (overridden) {
      value = own.value;
      change = store((v) => patchProject(setting, v));
      badge = <span className={styles.badgeProject}>This project</span>;
      action = (
        <button type="button" className={styles.action} onClick={() => reset(patchProject(setting, null))}>
          Reset to {format(global?.value)}
        </button>
      );
    } else {
      disabled = true;
      badge = <span className={styles.badge}>All projects: {format(value)}</span>;
      action = (
        <button type="button" className={styles.action} aria-label={`Override ${label} for this project`} onClick={() => run(patchProject(setting, value ?? overrideWith?.() ?? null))}>
          Override
        </button>
      );
    }
  } else if (global?.source === "global") {
    badge = <span className={styles.badgeChanged}>Changed</span>;
    action = (
      <button type="button" className={styles.action} aria-label={`Reset ${label} to the default`} onClick={() => reset(patch(setting, null))}>
        Reset
      </button>
    );
  } else {
    badge = <span className={styles.badge}>Default</span>;
  }
  // A setting the app doesn't act on yet can't be changed here: it would claim to do something it doesn't.
  if (unavailable) {
    disabled = true;
    action = null;
  }

  const storedInvalid = (global ?? own)?.warning === "stored_value_invalid";
  return (
    <Row
      label={label}
      help={storedInvalid ? `${help ? `${help} ` : ""}The stored value wasn't valid, so the default is used.` : help}
      note={unavailable ? "Not available yet." : note}
      setting={setting}
      source={
        <>
          {badge}
          {action}
        </>
      }
      error={invalid ?? error}
      rowRef={row}
    >
      {({ id, labelId, errorId }) => (
        <Control
          key={resets}
          id={id}
          labelId={labelId}
          label={label}
          value={value}
          disabled={disabled}
          onChange={change}
          onInvalid={setInvalid}
          errorId={errorId}
        />
      )}
    </Row>
  );
}

/** An Item for one setting: its row, and what search and the scope switch need to know. */
export function settingItem({ scope, ...row }: SettingRowProps & { scope?: Item["scope"] }): Item {
  return { label: row.label, terms: row.help, setting: row.setting, scope, render: () => <SettingRow {...row} /> };
}

/* ---------- Controls ---------- */

export interface Option {
  value: unknown;
  label: string;
}

export function selectControl(options: Option[]) {
  return function SelectControl(c: ControlProps) {
    // A stored value the list doesn't have still shows, as itself.
    const all = options.some((o) => o.value === c.value) ? options : [...options, { value: c.value, label: String(c.value) }];
    return (
      <select
        id={c.id}
        className={styles.select}
        value={String(c.value)}
        disabled={c.disabled}
        aria-invalid={c.errorId ? true : undefined}
        aria-describedby={c.errorId}
        onChange={(e) => c.onChange(all.find((o) => String(o.value) === e.target.value)?.value)}
      >
        {all.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>
            {o.label}
          </option>
        ))}
      </select>
    );
  };
}

export function switchControl(c: ControlProps) {
  const on = c.value === true;
  return (
    <button
      id={c.id}
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={c.labelId}
      aria-describedby={c.errorId}
      disabled={c.disabled}
      className={styles.switch}
      onClick={() => c.onChange(!on)}
    >
      <span className={styles.track} aria-hidden="true">
        <span className={styles.thumb} />
      </span>
      <span className={styles.switchText}>{on ? "On" : "Off"}</span>
    </button>
  );
}

/** Text typed here is stored on Enter or when the field is left. */
function useDraft(value: string) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return [draft, setDraft] as const;
}

export function numberControl({ min, max, unit }: { min: number; max: number; unit?: string }) {
  return function NumberControl(c: ControlProps) {
    const current = typeof c.value === "number" ? String(c.value) : "";
    const [draft, setDraft] = useDraft(current);
    // A refused value stays in the field, marked and linked to the error, until it is fixed or Reset.
    function commit() {
      if (draft === current) return c.onInvalid(null);
      const n = Number(draft);
      if (draft.trim() === "" || !Number.isInteger(n) || n < min || n > max) {
        c.onInvalid(`Enter a whole number from ${min} to ${max}.`);
        return;
      }
      c.onChange(n);
    }
    return (
      <span className={styles.number}>
        <input
          id={c.id}
          type="number"
          inputMode="numeric"
          autoComplete="off"
          min={min}
          max={max}
          step={1}
          value={draft}
          disabled={c.disabled}
          aria-invalid={c.errorId ? true : undefined}
          aria-describedby={c.errorId}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
        {unit && <span className={styles.unit}>{unit}</span>}
      </span>
    );
  };
}

/** A path; an empty field stores null when `emptyIsNull` (the setting's default). */
export function textControl({ placeholder, emptyIsNull = false }: { placeholder?: string; emptyIsNull?: boolean } = {}) {
  return function TextControl(c: ControlProps) {
    const current = typeof c.value === "string" ? c.value : "";
    const [draft, setDraft] = useDraft(current);
    function commit() {
      const text = draft.trim();
      if (text === current) return c.onInvalid(null);
      if (!text && !emptyIsNull) {
        setDraft(current);
        return;
      }
      c.onChange(text || null);
    }
    return (
      <input
        id={c.id}
        type="text"
        className={styles.text}
        spellCheck={false}
        autoComplete="off"
        placeholder={placeholder}
        value={draft}
        disabled={c.disabled}
        aria-invalid={c.errorId ? true : undefined}
        aria-describedby={c.errorId}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
      />
    );
  };
}
