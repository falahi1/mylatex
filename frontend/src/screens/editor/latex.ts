import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { HighlightStyle, indentUnit, StreamLanguage, syntaxHighlighting } from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { openSearchPanel, search, searchKeymap } from "@codemirror/search";
import { Compartment, EditorState, RangeSet, RangeSetBuilder, RangeValue, StateEffect, StateField, type Extension } from "@codemirror/state";
import {
  Decoration,
  type DecorationSet,
  drawSelection,
  EditorView,
  gutter,
  GutterMarker,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  ViewPlugin,
} from "@codemirror/view";
import { tags } from "@lezer/highlight";
import { effectiveValue, useSettings } from "../../stores/settings";
import type { Marker } from "../../stores/editor";

/* ---------- Look: everything from the CSS custom properties of spec 4.1; no italics (4.2). ---------- */

const highlight = HighlightStyle.define([
  { tag: tags.tagName, color: "var(--syntax-command)" },
  { tag: [tags.atom, tags.string], color: "var(--syntax-argument)" },
  { tag: [tags.keyword, tags.special(tags.variableName), tags.number], color: "var(--syntax-math)" },
  { tag: tags.comment, color: "var(--syntax-comment)", fontStyle: "normal" },
]);

const theme = EditorView.theme({
  "&": { height: "100%", fontSize: "var(--code-size)", backgroundColor: "var(--bg-editor)", color: "var(--text-primary)" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": { fontFamily: "var(--font-code)", lineHeight: "1.5" },
  ".cm-content": { caretColor: "var(--accent)" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)", borderLeftWidth: "2px" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": {
    backgroundColor: "var(--text-selection)",
  },
  ".cm-gutters": {
    backgroundColor: "var(--bg-editor)",
    color: "var(--text-tertiary)",
    border: "none",
    fontVariantNumeric: "tabular-nums",
  },
  ".cm-activeLineGutter": { backgroundColor: "transparent" },
  // The caret line's number shows where the focus is.
  "&.cm-focused .cm-activeLineGutter": { color: "var(--text-primary)" },
  ".cm-panels": { backgroundColor: "var(--bg-panel)", color: "var(--text-primary)", fontFamily: "var(--font-ui)", fontSize: "12px" },
  ".cm-panels.cm-panels-top": { borderBottom: "1px solid var(--border-subtle)" },
  ".cm-panel.cm-search input, .cm-panel.cm-search button": { fontFamily: "var(--font-ui)", fontSize: "12px" },
  ".cm-textfield": {
    backgroundColor: "var(--bg-editor)",
    color: "var(--text-primary)",
    border: "1px solid var(--border-strong)",
    borderRadius: "var(--radius-sm)",
  },
  ".cm-button": {
    backgroundImage: "none",
    backgroundColor: "var(--bg-elevated)",
    color: "var(--text-primary)",
    border: "1px solid var(--border-strong)",
    borderRadius: "var(--radius-button)",
  },
  ".cm-button:hover": { backgroundColor: "var(--bg-hover)" },
  ".cm-panel button[name=close]": { color: "var(--text-secondary)" },
  ".cm-searchMatch": { backgroundColor: "var(--bg-selected)", outline: "1px solid var(--border-strong)" },
  ".cm-searchMatch.cm-searchMatch-selected": { backgroundColor: "var(--text-selection)" },
  ":is(.cm-textfield, .cm-button, .cm-panel button):focus-visible": { outline: "2px solid var(--focus)", outlineOffset: "1px" },
  // Problem markers (spec 6.4): a dot for an error, a triangle for a warning, a wavy line, a light tint on error lines.
  ".cm-problem-gutter": { width: "12px" },
  ".cm-problem-gutter .cm-gutterElement": { display: "flex", alignItems: "center", justifyContent: "center" },
  ".cm-problem-error": { width: "8px", height: "8px", borderRadius: "50%", backgroundColor: "var(--error)" },
  ".cm-problem-warning": { width: "10px", height: "9px", backgroundColor: "var(--warning)", clipPath: "polygon(50% 0, 100% 100%, 0 100%)" },
  ".cm-errorLine": { backgroundColor: "var(--error-bg)" },
  ".cm-flashLine": { backgroundColor: "color-mix(in srgb, var(--accent) 25%, transparent)" },
  ".cm-flashLine-fade0": { animation: "cm-flash-fade0 1s ease-out forwards" },
  ".cm-flashLine-fade1": { animation: "cm-flash-fade1 1s ease-out forwards" },
  "@keyframes cm-flash-fade0": { from: { backgroundColor: "color-mix(in srgb, var(--accent) 25%, transparent)" }, to: { backgroundColor: "transparent" } },
  "@keyframes cm-flash-fade1": { from: { backgroundColor: "color-mix(in srgb, var(--accent) 25%, transparent)" }, to: { backgroundColor: "transparent" } },
  ".cm-wavy-error": { textDecoration: "underline wavy var(--error)", textDecorationSkipInk: "none", textUnderlineOffset: "3px" },
  ".cm-wavy-warning": { textDecoration: "underline wavy var(--warning)", textDecorationSkipInk: "none", textUnderlineOffset: "3px" },
});

/* ---------- Markers: kept as positions, so CodeMirror maps them through edits until the next build. ---------- */

class MarkerValue extends RangeValue {
  constructor(readonly severity: Marker["severity"], readonly message: string) {
    super();
  }
  // Text inserted at the start of the marked line pushes the marker down with its line.
  startSide = 1;
  endSide = 1;
  point = true;
  eq(other: RangeValue) {
    return other instanceof MarkerValue && other.severity === this.severity && other.message === this.message;
  }
}

class ProblemGutterMarker extends GutterMarker {
  constructor(readonly severity: "error" | "warning", readonly message: string) {
    super();
  }
  eq(other: GutterMarker) {
    return other instanceof ProblemGutterMarker && other.severity === this.severity && other.message === this.message;
  }
  toDOM() {
    const el = document.createElement("span");
    el.className = `cm-problem-${this.severity}`;
    el.title = this.message;
    el.setAttribute("role", "img");
    el.setAttribute("aria-label", `${this.severity === "error" ? "Error" : "Warning"}: ${this.message}`);
    return el;
  }
}

interface Placed {
  marks: RangeSet<MarkerValue>;
  decorations: DecorationSet;
  gutter: RangeSet<GutterMarker>;
}

const setMarkersEffect = StateEffect.define<Marker[]>();
const RANK = { error: 0, warning: 1, info: 2 } as const;

function place(state: EditorState, marks: RangeSet<MarkerValue>): Placed {
  // Group by line; the worst severity draws the line.
  const lines = new Map<number, MarkerValue[]>();
  for (let it = marks.iter(); it.value; it.next()) {
    const n = state.doc.lineAt(it.from).number;
    lines.set(n, [...(lines.get(n) ?? []), it.value]);
  }
  const decos = new RangeSetBuilder<Decoration>();
  const gutters = new RangeSetBuilder<GutterMarker>();
  for (const n of [...lines.keys()].sort((a, b) => a - b)) {
    const values = lines.get(n)!.sort((a, b) => RANK[a.severity] - RANK[b.severity]);
    const worst = values[0].severity;
    if (worst === "info") continue;
    const line = state.doc.line(n);
    const message = values.map((v) => v.message).join("\n");
    if (worst === "error") decos.add(line.from, line.from, Decoration.line({ class: "cm-errorLine" }));
    if (line.to > line.from) decos.add(line.from, line.to, Decoration.mark({ class: `cm-wavy-${worst}`, attributes: { title: message } }));
    gutters.add(line.from, line.from, new ProblemGutterMarker(worst, message));
  }
  return { marks, decorations: decos.finish(), gutter: gutters.finish() };
}

const markerField = StateField.define<Placed>({
  create: (state) => place(state, RangeSet.empty),
  update(value, tr) {
    let marks = value.marks.map(tr.changes);
    for (const e of tr.effects) {
      if (!e.is(setMarkersEffect)) continue;
      const doc = tr.state.doc;
      const ranges = e.value
        .filter((m) => m.line >= 1 && m.line <= doc.lines)
        .map((m) => new MarkerValue(m.severity, m.message).range(doc.line(m.line).from));
      marks = RangeSet.of(ranges, true);
    }
    return marks === value.marks ? value : place(tr.state, marks);
  },
  provide: (f) => EditorView.decorations.from(f, (v) => v.decorations),
});

/** Replaces the markers shown in `view` (a new build's problems for this file). */
export function setMarkers(view: EditorView, markers: Marker[]) {
  view.dispatch({ effects: setMarkersEffect.of(markers) });
}

/* ---------- The line a Ctrl+click in the PDF lands on: marked for 1 s. ---------- */

export const FLASH_MS = 1000;
const flashEffect = StateEffect.define<{ from: number; calm: boolean; n: number } | null>();

const flashField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(value, tr) {
    for (const e of tr.effects) {
      if (!e.is(flashEffect)) continue;
      return e.value === null ? Decoration.none : Decoration.set(Decoration.line({ class: e.value.calm ? "cm-flashLine" : `cm-flashLine cm-flashLine-fade${e.value.n}` }).range(e.value.from));
    }
    return value.map(tr.changes);
  },
  provide: (f) => EditorView.decorations.from(f),
});

const flashTimers = new WeakMap<EditorView, ReturnType<typeof setTimeout>>();
let flashes = 0;

/** Takes the flash off at once (a tab switch or the editor closing); the pending timer goes with it. */
export function clearFlash(view: EditorView) {
  const timer = flashTimers.get(view);
  if (timer === undefined) return;
  clearTimeout(timer);
  flashTimers.delete(view);
  view.dispatch({ effects: flashEffect.of(null) });
}

/** Marks the line starting at `from` for FLASH_MS: a fading highlight, or under reduced motion a static one. */
export function flashLine(view: EditorView, from: number) {
  clearTimeout(flashTimers.get(view));
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Two alternating animations, so a repeat flash on the same line restarts the fade.
  view.dispatch({ effects: flashEffect.of({ from, calm, n: flashes++ % 2 }) });
  flashTimers.set(
    view,
    setTimeout(() => {
      flashTimers.delete(view);
      view.dispatch({ effects: flashEffect.of(null) });
    }, FLASH_MS),
  );
}

/** Where the markers are now, after the edits since they were set. */
export function markersOf(state: EditorState): Marker[] {
  const out: Marker[] = [];
  for (let it = state.field(markerField).marks.iter(); it.value; it.next()) {
    out.push({ line: state.doc.lineAt(it.from).number, severity: it.value.severity, message: it.value.message });
  }
  return out;
}

/* ---------- Ctrl + mouse wheel: code size (spec 4.3), 8 to 40 px. ---------- */

export const CODE_SIZE_MIN = 8;
export const CODE_SIZE_MAX = 40;
const CODE_SIZE_DEFAULT = 13;
let sizeTarget: number | null = null; // the size asked for and not yet confirmed, so fast wheel steps add up

export function stepCodeSize(delta: number) {
  const { project, patch, patchProject } = useSettings.getState();
  const current = effectiveValue("editor.font_size");
  const base = sizeTarget ?? (typeof current === "number" ? current : CODE_SIZE_DEFAULT);
  const next = Math.min(CODE_SIZE_MAX, Math.max(CODE_SIZE_MIN, base + delta));
  if (next === base) return;
  sizeTarget = next;
  // A project with its own code size changes that one; otherwise the size for all projects changes.
  const own = project?.values?.["editor.font_size"]?.source === "project";
  void (own ? patchProject : patch)("editor.font_size", next)
    .catch(() => {})
    .finally(() => {
      if (sizeTarget === next) sizeTarget = null;
    });
}

const ctrlWheel = ViewPlugin.define((view) => {
  const onWheel = (e: WheelEvent) => {
    if (!e.ctrlKey || e.deltaY === 0) return;
    e.preventDefault(); // not the page zoom
    stepCodeSize(e.deltaY < 0 ? 1 : -1);
  };
  // Not passive: the browser's own Ctrl+wheel zoom has to be stopped.
  view.dom.addEventListener("wheel", onWheel, { passive: false });
  return { destroy: () => view.dom.removeEventListener("wheel", onWheel) };
});

/* ---------- Line wrapping and tab width: editor.wrap (on by default) and editor.tab_width, as resolved for the open
   project, in a compartment so a change applies live. ---------- */

const wrapCompartment = new Compartment();
const TAB_WIDTH_DEFAULT = 2;
let layout: { wrap: boolean; tab: number; extension: Extension } | null = null;

/** The same Extension while the values are the same, so syncWrap can tell when nothing changed. */
function wrapping(): Extension {
  const wrap = effectiveValue("editor.wrap") !== false;
  const width = effectiveValue("editor.tab_width");
  const tab = typeof width === "number" ? width : TAB_WIDTH_DEFAULT;
  if (layout?.wrap !== wrap || layout.tab !== tab) {
    layout = { wrap, tab, extension: [wrap ? EditorView.lineWrapping : [], EditorState.tabSize.of(tab), indentUnit.of(" ".repeat(tab))] };
  }
  return layout.extension;
}

/** Wraps long lines and sets the tab width as the settings say, for a new state. */
export const lineWrap = (): Extension => wrapCompartment.of(wrapping());

/** Brings the view's wrapping and tab width in line with the settings, if they aren't already. */
export function syncWrap(view: EditorView) {
  const want = wrapping();
  if (wrapCompartment.get(view.state) !== want) view.dispatch({ effects: wrapCompartment.reconfigure(want) });
}

/** The conflict view's changed lines (spec 4.1 diff tokens): removed on your side, added on the file's. */
const mergeTheme = EditorView.theme({
  "&.cm-merge-a .cm-changedLine": { backgroundColor: "var(--diff-del)" },
  "&.cm-merge-b .cm-changedLine": { backgroundColor: "var(--diff-add)" },
});

/** One side of the conflict view: the editor's look, read-only. */
export function readOnlyLatex(label: string): Extension[] {
  return [
    lineNumbers(),
    StreamLanguage.define(stex),
    syntaxHighlighting(highlight),
    theme,
    mergeTheme,
    EditorState.readOnly.of(true),
    lineWrap(),
    EditorView.contentAttributes.of({ "aria-label": label }),
  ];
}

/** The editor's extensions: stex, line numbers, search (Ctrl+F, Ctrl+H), history, theme, markers, Ctrl+wheel. */
export function latexExtensions(): Extension[] {
  return [
    lineNumbers(),
    highlightActiveLineGutter(),
    gutter({ class: "cm-problem-gutter", markers: (v) => v.state.field(markerField).gutter }),
    history(),
    drawSelection(),
    search({ top: true }),
    // Tab indents; CodeMirror's own escape (Escape then Tab, or Ctrl+M) leaves the editor by keyboard.
    keymap.of([
      { key: "Mod-h", run: openSearchPanel, preventDefault: true },
      ...searchKeymap,
      ...historyKeymap,
      ...defaultKeymap,
      indentWithTab,
    ]),
    StreamLanguage.define(stex),
    syntaxHighlighting(highlight),
    theme,
    markerField,
    flashField,
    ctrlWheel,
  ];
}
