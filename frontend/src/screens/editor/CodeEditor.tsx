import { EditorState, Transaction, type Extension, type Text } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { useEffect, useLayoutEffect, useRef } from "react";
import { agentMarks, syncAgentBlocks } from "../../agent/marks";
import { useAgent } from "../../agent/store";
import { useEditor, type Marker, type Tab } from "../../stores/editor";
import { nameOf } from "../../stores/editorShared";
import { useSettings } from "../../stores/settings";
import { clearFlash, flashLine, latexExtensions, lineWrap, setMarkers, syncWrap } from "./latex";
import styles from "./EditorScreen.module.css";

const TAB_HELP_ID = "editor-tab-help";
/** Scrolling settles this long before its position goes to the store (and from there to the session). */
const SCROLL_SETTLE_MS = 300;
const tabOf = (id: number | null): Tab | undefined => useEditor.getState().tabs.find((t) => t.id === id);
const carriesFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");

/** Files dropped from Explorer are not pasted into the text (they go onto the file tree); moving selected text still works. */
const refuseFileDrops = EditorView.domEventHandlers({
  dragover: (e) => {
    if (!carriesFiles(e)) return false;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "none";
    return true;
  },
  drop: (e) => {
    if (!carriesFiles(e)) return false;
    e.preventDefault();
    return true;
  },
});

/** The document offset of a 1-based line and column, kept inside the document. */
function offsetOf(doc: Text, cursor: Tab["cursor"]): number {
  const line = doc.line(Math.min(Math.max(1, cursor.line), doc.lines));
  return line.from + Math.min(Math.max(0, cursor.column - 1), line.length);
}

/** The one change that turns `a` into `b`: what lies between their common start and their common end. */
function changeBetween(a: string, b: string) {
  const n = Math.min(a.length, b.length);
  let start = 0;
  while (start < n && a.charCodeAt(start) === b.charCodeAt(start)) start++;
  let end = 0;
  while (end < n - start && a.charCodeAt(a.length - 1 - end) === b.charCodeAt(b.length - 1 - end)) end++;
  return { from: start, to: a.length - end, insert: b.slice(start, b.length - end) };
}

/** The editor's view while it is mounted. */
let mounted: EditorView | null = null;

/** Puts the keyboard focus in the editor, e.g. after History's Back to current. */
export function focusEditor() {
  mounted?.focus();
}

/**
 * One CodeMirror view for the active tab. Each tab keeps its own EditorState (undo history, selection),
 * so switching tabs swaps states. States go by the tab's id: its path changes when the file moves. Typing goes to the editor store; text the store changes (a reload) comes back.
 */
export function CodeEditor({ hidden = false }: { hidden?: boolean }) {
  const active = useEditor((s) => s.tabs.find((t) => t.path === s.active)?.id ?? null);
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const states = useRef(new Map<number, EditorState>());
  /** The text each state holds, as last sent to or taken from the store. */
  const synced = useRef(new Map<number, string>());
  const appliedMarkers = useRef(new Map<number, Marker[] | undefined>());
  const shown = useRef<number | null>(null);
  /** The path the shown tab had when its name and agent marks were last brought up to date. */
  const shownPath = useRef<string | null>(null);
  const shared = useRef<Extension[] | null>(null);
  /** A hidden editor reports scrollTop 0: it mustn't overwrite where the tab was. */
  const hostHidden = () => host.current?.hidden ?? false;
  /** Whether the editor was hidden before this render: a tab switch reads it before the new value applies. */
  const wasHidden = useRef(hidden);

  function newExtensions(): Extension[] {
    shared.current ??= [
      refuseFileDrops,
      ...latexExtensions(),
      agentMarks(),
      EditorView.updateListener.of((u) => {
        const tab = tabOf(shown.current);
        if (!tab) return;
        const { path, id } = tab;
        const { setText, setView } = useEditor.getState();
        if (u.docChanged && !u.transactions.some((tr) => tr.annotation(Transaction.remote))) {
          const text = u.state.doc.toString();
          synced.current.set(id, text);
          setText(path, text);
        }
        if (u.docChanged || u.selectionSet) {
          const head = u.state.selection.main.head;
          const line = u.state.doc.lineAt(head);
          setView(path, { cursor: { line: line.number, column: head - line.from + 1 } });
        }
      }),
      EditorView.contentAttributes.of(() => ({ "aria-label": `Text of ${nameOf(tabOf(shown.current)?.path ?? "")}`, "aria-describedby": TAB_HELP_ID })),
    ];
    return [shared.current, lineWrap()];
  }

  /** Brings the shown document in line with the store's text (a reload from disk, an agent's edit). */
  function follow(id: number, text: string) {
    const v = view.current;
    if (!v || synced.current.get(id) === text) return;
    synced.current.set(id, text);
    v.dispatch({
      // Only the part that differs: the cursor, and the marks on the rest of the text, stay where they are.
      changes: changeBetween(v.state.doc.toString(), text),
      annotations: [Transaction.remote.of(true), Transaction.addToHistory.of(false)],
    });
  }

  function applyMarkers(id: number, markers: Marker[] | undefined) {
    const v = view.current;
    if (!v || appliedMarkers.current.get(id) === markers) return;
    appliedMarkers.current.set(id, markers);
    setMarkers(v, markers ?? []);
  }

  /** A jump to a problem (or any line): the cursor goes there once its tab is the one shown. */
  function applyJump() {
    const v = view.current;
    const jump = useEditor.getState().jump;
    if (!v || !jump || tabOf(shown.current)?.path !== jump.path) return;
    useEditor.getState().clearJump();
    const line = v.state.doc.line(Math.min(Math.max(1, jump.line), v.state.doc.lines));
    v.dispatch({ selection: { anchor: line.from }, effects: EditorView.scrollIntoView(line.from, { y: "center" }) });
    if (jump.flash) flashLine(v, line.from);
    v.focus();
  }

  useLayoutEffect(() => {
    const v = new EditorView({ parent: host.current! });
    view.current = v;
    mounted = v;
    let settle: ReturnType<typeof setTimeout> | null = null;
    const onScroll = () => {
      if (settle) clearTimeout(settle);
      settle = setTimeout(() => {
        const path = tabOf(shown.current)?.path;
        if (path && !hostHidden()) useEditor.getState().setView(path, { scrollTop: v.scrollDOM.scrollTop });
      }, SCROLL_SETTLE_MS);
    };
    v.scrollDOM.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      if (settle) clearTimeout(settle);
      v.scrollDOM.removeEventListener("scroll", onScroll);
      const path = tabOf(shown.current)?.path;
      if (path && !hostHidden()) useEditor.getState().setView(path, { scrollTop: v.scrollDOM.scrollTop });
      clearFlash(v);
      v.destroy();
      if (mounted === v) mounted = null;
      view.current = null;
      shown.current = null;
    };
  }, []);

  // Tab switch: keep the old state, show the new one where it was left.
  useLayoutEffect(() => {
    const v = view.current;
    if (!v) return;
    const prev = shown.current;
    const left = tabOf(prev);
    if (prev !== null && prev !== active && left) {
      clearFlash(v); // the mark belongs to a jump just made; it must not wait in the saved state
      states.current.set(prev, v.state);
      if (!wasHidden.current) useEditor.getState().setView(left.path, { scrollTop: v.scrollDOM.scrollTop });
    }
    const tab = tabOf(active);
    if (active === null || !tab || prev === active) return;
    let state = states.current.get(active);
    if (!state) {
      // A restored tab comes back with its cursor where it was.
      state = EditorState.create({ doc: tab.text, extensions: newExtensions() });
      state = state.update({ selection: { anchor: offsetOf(state.doc, tab.cursor) } }).state;
      synced.current.set(active, tab.text);
      appliedMarkers.current.delete(active);
    }
    shown.current = active;
    shownPath.current = tab.path;
    v.setState(state);
    syncWrap(v); // a kept state has the wrapping it had when it was last shown
    follow(active, tab.text);
    syncAgentBlocks(v, tab.path);
    applyMarkers(active, useEditor.getState().markers[tab.path]);
    v.scrollDOM.scrollTop = tab.scrollTop;
    applyJump();
  }, [active]);

  useLayoutEffect(() => {
    wasHidden.current = hidden;
  });

  // Settings → editor: editor.wrap applies to the shown tab at once, to the others when they are shown.
  useEffect(
    () =>
      useSettings.subscribe(() => {
        if (view.current && shown.current !== null) syncWrap(view.current);
      }),
    [],
  );

  // Store → editor: reloaded text, new markers; closed tabs drop their states.
  useEffect(
    () =>
      useEditor.subscribe((s) => {
        // A closed tab's marks of other programs' changes go with it.
        useAgent.getState().pruneOutside((p) => s.tabs.some((t) => t.path === p));
        for (const id of [...states.current.keys(), ...synced.current.keys()]) {
          if (s.tabs.some((t) => t.id === id)) continue;
          states.current.delete(id);
          synced.current.delete(id);
          appliedMarkers.current.delete(id);
        }
        const tab = tabOf(shown.current);
        if (!tab) return;
        follow(tab.id, tab.text);
        if (view.current && shownPath.current !== tab.path) {
          // The file moved: the editor's label and the agents' marks go by its path.
          shownPath.current = tab.path;
          view.current.dispatch({});
          syncAgentBlocks(view.current, tab.path);
        }
        applyMarkers(tab.id, s.markers[tab.path]);
        applyJump();
      }),
    [],
  );

  // Pending agent changes → the shown tab's blocks (after the text they are in has arrived through follow).
  useEffect(
    () =>
      useAgent.subscribe(() => {
        const tab = tabOf(shown.current);
        if (view.current && tab) syncAgentBlocks(view.current, tab.path);
      }),
    [],
  );

  return (
    <>
      <div ref={host} className={styles.code} hidden={hidden} />
      <p id={TAB_HELP_ID} hidden>
        Tab indents. Press Escape then Tab to leave the editor.
      </p>
    </>
  );
}
