import { RangeSetBuilder, StateEffect, StateField, Transaction, type ChangeSet, type EditorState, type Extension } from "@codemirror/state";
import { Decoration, type DecorationSet, EditorView, gutter, GutterMarker, WidgetType } from "@codemirror/view";
import { notify } from "../screens/Notices";
import { AGENT_TINT_PERCENT } from "../theme/tokens";
import { locate } from "./anchor";
import { isOutside } from "./outside";
import { colourOf, useAgent, type AgentChange } from "./store";

/*
 * Pending agent changes in the editor (spec 6.5): the block's lines get a coloured edge in the gutter and a light tint,
 * and a bar above it: "<label> rewrote N lines · HH:MM · <reason>", Keep, Undo, Show old. A block is placed by its
 * text once (anchor.ts), then follows the edits (CodeMirror mapping). Typing inside it keeps it: it is the user's now.
 */

interface Block {
  change: AgentChange;
  from: number;
  to: number;
}
interface Blocks {
  blocks: Block[];
  /** Blocks whose old text is shown under the bar. */
  open: ReadonlySet<string>;
}

const placeBlocks = StateEffect.define<{ add: Block[]; remove: string[] }>();
const toggleOld = StateEffect.define<string>();

/** Whether a change of [fromA, toA] in the old text touches the block's own lines. */
function touches(state: EditorState, b: Block, fromA: number, toA: number): boolean {
  const openEnd = b.to === state.doc.length || state.doc.sliceString(b.to - 1, b.to) !== "\n";
  return toA >= b.from && (fromA < b.to || (fromA === b.to && openEnd));
}

/** The blocks a user's (not a reload's or an agent's) transaction typed into. */
function typedInto(tr: Transaction): Block[] {
  if (!tr.docChanged || tr.annotation(Transaction.remote)) return [];
  const blocks = tr.startState.field(blocksField).blocks;
  const hit = new Set<Block>();
  tr.changes.iterChangedRanges((fromA, toA) => {
    for (const b of blocks) if (touches(tr.startState, b, fromA, toA)) hit.add(b);
  });
  return [...hit];
}

const mapBlock = (b: Block, changes: ChangeSet): Block => ({ ...b, from: changes.mapPos(b.from, 1), to: Math.max(changes.mapPos(b.from, 1), changes.mapPos(b.to, -1)) });

const blocksField = StateField.define<Blocks>({
  create: () => ({ blocks: [], open: new Set() }),
  update(value, tr) {
    let { blocks, open } = value;
    if (tr.docChanged) {
      const typed = new Set(typedInto(tr));
      blocks = blocks.filter((b) => !typed.has(b)).map((b) => mapBlock(b, tr.changes));
    }
    for (const e of tr.effects) {
      if (e.is(placeBlocks)) {
        const gone = new Set(e.value.remove);
        blocks = [...blocks.filter((b) => !gone.has(b.change.id)), ...e.value.add].sort((a, b) => a.from - b.from);
      } else if (e.is(toggleOld)) {
        const next = new Set(open);
        if (!next.delete(e.value)) next.add(e.value);
        open = next;
      }
    }
    return blocks === value.blocks && open === value.open ? value : { blocks, open };
  },
});

/** HH:MM in the user's locale (spec 6.5: "rewrote 2 lines · 14:32"). */
const clock = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const time = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : clock.format(d);
};

function button(label: string, onClick: () => void): HTMLButtonElement {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "cm-agent-button";
  b.textContent = label;
  b.addEventListener("click", onClick);
  return b;
}

class BarWidget extends WidgetType {
  constructor(
    readonly change: AgentChange,
    readonly open: boolean,
  ) {
    super();
  }
  eq(other: BarWidget) {
    return other.change === this.change && other.open === this.open;
  }
  toDOM(view: EditorView) {
    const c = this.change;
    const lines = c.end_line - c.start_line + 1;
    const outside = isOutside(c.id);
    const bar = document.createElement("div");
    bar.className = "cm-agent-bar";
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", outside ? c.label : `Change by ${c.label}`);
    bar.style.setProperty("--agent-colour", colourOf(c.colour));
    const text = document.createElement("p");
    text.className = "cm-agent-text";
    const label = document.createElement("strong");
    label.className = "cm-agent-label";
    label.style.color = colourOf(c.colour);
    label.translate = false; // an agent's name, not words to translate
    label.textContent = c.label;
    const size = `${lines} ${lines === 1 ? "line" : "lines"}`;
    const what = [outside ? size : `rewrote ${size}`, time(c.created_at), c.reason].filter(Boolean).join(" · ");
    text.append(label, outside ? ` · ${what}` : ` ${what}`);
    // Added lines and a created file replaced nothing: there is no old text.
    const toggle = () => view.dispatch({ effects: toggleOld.of(c.id) });
    const show = c.before_text === "" ? null : button(this.open ? "Hide old" : "Show old", toggle);
    show?.setAttribute("aria-expanded", String(this.open));
    const actions = document.createElement("div");
    actions.className = "cm-agent-actions";
    actions.append(
      button("Keep", () => useAgent.getState().keep(c.id)),
      button("Undo", () => (outside ? undoOutside(view, c.id) : void useAgent.getState().undo(c.id))),
      ...(show ? [show] : []),
    );
    bar.append(text, actions);
    if (this.open) {
      const old = document.createElement("pre");
      old.className = "cm-agent-old";
      old.setAttribute("aria-label", "Old text");
      old.textContent = c.before_text;
      bar.append(old);
    }
    return bar;
  }
  ignoreEvent() {
    return true; // its buttons, and selecting the old text to copy, are not the editor's
  }
}

class EdgeMarker extends GutterMarker {
  constructor(readonly colour: string) {
    super();
  }
  eq(other: GutterMarker) {
    return other instanceof EdgeMarker && other.colour === this.colour;
  }
  toDOM() {
    const el = document.createElement("span");
    el.className = "cm-agent-edge";
    el.style.backgroundColor = colourOf(this.colour);
    return el;
  }
}

/** The marked lines, in order: [line start, the blocks on it]. Two changes to one line share it: it is drawn once. */
function blockLines(state: EditorState): [number, Block[]][] {
  const out = new Map<number, Block[]>();
  for (const b of state.field(blocksField).blocks) {
    const first = state.doc.lineAt(b.from).number;
    const last = state.doc.lineAt(Math.max(b.from, b.to - 1)).number;
    for (let n = first; n <= last; n++) {
      const from = state.doc.line(n).from;
      out.set(from, [...(out.get(from) ?? []), b]);
    }
  }
  return [...out].sort((a, b) => a[0] - b[0]);
}

const decorations = EditorView.decorations.compute([blocksField], (state): DecorationSet => {
  const { open } = state.field(blocksField);
  const builder = new RangeSetBuilder<Decoration>();
  const barred = new Set<Block>();
  for (const [from, on] of blockLines(state)) {
    for (const b of on) {
      if (barred.has(b)) continue;
      barred.add(b);
      builder.add(from, from, Decoration.widget({ widget: new BarWidget(b.change, open.has(b.change.id)), block: true, side: -1 }));
    }
    const colour = colourOf(on[on.length - 1].change.colour);
    const tint = `color-mix(in srgb, ${colour} ${AGENT_TINT_PERCENT}%, var(--bg-editor))`;
    builder.add(from, from, Decoration.line({ class: "cm-agent-line", attributes: { style: `--agent-colour: ${colour}; background-color: ${tint}` } }));
  }
  return builder.finish();
});

const edges = gutter({
  class: "cm-agent-gutter",
  markers: (view) => {
    const builder = new RangeSetBuilder<GutterMarker>();
    for (const [from, on] of blockLines(view.state)) builder.add(from, from, new EdgeMarker(on[on.length - 1].change.colour));
    return builder.finish();
  },
});

/** Typing inside a pending block keeps it (spec 6.5). */
const keepTyped = EditorView.updateListener.of((u) => {
  for (const tr of u.transactions) for (const b of typedInto(tr)) useAgent.getState().keep(b.change.id);
});

const theme = EditorView.theme({
  ".cm-agent-gutter": { width: "3px" },
  ".cm-agent-gutter .cm-gutterElement": { padding: "0" },
  ".cm-agent-edge": { display: "block", width: "3px", height: "100%" },
  ".cm-agent-bar": {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: "4px 8px",
    padding: "2px 8px",
    borderLeft: "3px solid var(--agent-colour)",
    backgroundColor: "var(--bg-panel)",
    color: "var(--text-primary)",
    fontFamily: "var(--font-ui)",
    fontSize: "12px",
  },
  ".cm-agent-text": { flex: "1 1 auto", minWidth: "0", margin: "0", overflowWrap: "anywhere" },
  ".cm-agent-actions": { display: "flex", gap: "4px", flex: "none" },
  ".cm-agent-button": {
    padding: "1px 8px",
    border: "1px solid var(--border-strong)",
    borderRadius: "var(--radius-button)",
    backgroundColor: "var(--bg-elevated)",
    color: "var(--text-primary)",
    font: "inherit",
    cursor: "pointer",
    touchAction: "manipulation",
  },
  ".cm-agent-button:hover": { backgroundColor: "var(--bg-hover)" },
  ".cm-agent-button:focus-visible": { outline: "2px solid var(--focus)", outlineOffset: "1px" },
  ".cm-agent-old": {
    flexBasis: "100%",
    margin: "0",
    padding: "4px 8px",
    backgroundColor: "var(--bg-editor)",
    color: "var(--text-secondary)",
    fontFamily: "var(--font-code)",
    whiteSpace: "pre-wrap",
    userSelect: "text",
  },
});

/** The editor extension for agent blocks; syncAgentBlocks fills it. */
export function agentMarks(): Extension {
  return [blocksField, decorations, edges, keepTyped, theme];
}

/** Undo of another program's change: the block's old text goes back as the user's own unsaved edit. */
function undoOutside(view: EditorView, id: string) {
  const b = view.state.field(blocksField).blocks.find((x) => x.change.id === id);
  useAgent.getState().remove(id);
  if (b) view.dispatch({ changes: { from: b.from, to: b.to, insert: b.change.before_text }, userEvent: "input" });
}

/** Brings the view's blocks in line with the pending changes of `path`: new ones placed by their text, resolved ones gone. */
export function syncAgentBlocks(view: EditorView, path: string) {
  const state = view.state;
  const { blocks } = state.field(blocksField, false) ?? { blocks: [] };
  const { changes, outside } = useAgent.getState();
  const pending = [...changes, ...outside].filter((c) => c.path === path);
  const remove = blocks.filter((b) => !pending.some((c) => c.id === b.change.id)).map((b) => b.change.id);
  const add: Block[] = [];
  const dropped: string[] = [];
  /** Agents whose pending block an outside change landed on. */
  const overAgents = new Set<string>();
  const text = state.doc.toString();
  // Text put in right above a block, starting with the same characters, pulls its start up: back to its own lines.
  const moved: Block[] = [];
  let kept = blocks
    .filter((b) => !remove.includes(b.change.id))
    .map((b) => {
      const at = b.change.created || text.slice(b.from, b.to) === b.change.after_text ? null : locate(text, b.change);
      if (at === null) return b;
      const back = { ...b, from: at, to: at + b.change.after_text.length };
      moved.push(back);
      return back;
    });
  const overlaps = (a: Block, b: Block) => a.from < Math.max(b.to, b.from + 1) && b.from < Math.max(a.to, a.from + 1);
  for (const c of pending) {
    if (blocks.some((b) => b.change.id === c.id)) continue;
    const outside = isOutside(c.id);
    // An agent's created file is the whole text; another program's inserted lines are placed like any other block.
    const at = c.created ? (text === c.after_text ? 0 : null) : locate(text, c);
    if (at === null) continue;
    const block = { change: c, from: at, to: at + c.after_text.length };
    // Never two bars over the same lines: a mark of another program's change gives way to an agent's block, whichever
    // came first.
    if (outside) {
      const over = [...kept, ...add].filter((b) => overlaps(b, block));
      if (over.length > 0) {
        dropped.push(c.id);
        for (const b of over) if (!isOutside(b.change.id)) overAgents.add(b.change.label);
        continue;
      }
    }
    if (!outside) {
      const under = kept.filter((b) => isOutside(b.change.id) && overlaps(b, block)).map((b) => b.change.id);
      remove.push(...under);
      dropped.push(...under);
      kept = kept.filter((b) => !under.includes(b.change.id));
    }
    add.push(block);
  }
  add.push(...moved.filter((b) => kept.includes(b)));
  remove.push(...moved.map((b) => b.change.id));
  if (add.length || remove.length) view.dispatch({ effects: placeBlocks.of({ add, remove }) });
  for (const id of dropped) useAgent.getState().remove(id);
  // The outside mark is gone, but the agent's Undo may now find other text there: say so (once per file per outside change).
  if (overAgents.size > 0) notify({ text: `${path} was changed by another program; ${[...overAgents].join(" and ")}'s pending change there may no longer undo.` });
}
