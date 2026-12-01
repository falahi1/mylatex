import { afterEach, expect, test } from "vitest";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { latexExtensions, markersOf, setMarkers } from "./latex";

let view: EditorView | null = null;
afterEach(() => {
  view?.destroy();
  view = null;
});

function make(doc: string) {
  const parent = document.createElement("div");
  document.body.append(parent);
  view = new EditorView({ parent, state: EditorState.create({ doc, extensions: latexExtensions() }) });
  return view;
}

test("latex: markers follow inserted lines above them", () => {
  const v = make("\\documentclass{article}\n\\begin{document}\n\\cite{x}\n$a^2$\n\\end{document}\n");
  setMarkers(v, [
    { line: 3, severity: "error", message: "Undefined citation" },
    { line: 4, severity: "warning", message: "Something" },
  ]);
  expect(markersOf(v.state)).toEqual([
    { line: 3, severity: "error", message: "Undefined citation" },
    { line: 4, severity: "warning", message: "Something" },
  ]);
  expect(v.dom.querySelectorAll(".cm-problem-error").length).toBe(1);
  expect(v.dom.querySelectorAll(".cm-problem-warning").length).toBe(1);
  expect(v.dom.querySelector(".cm-errorLine")).not.toBeNull();
  expect(v.dom.querySelector(".cm-wavy-error")?.textContent).toBe("\\cite{x}");

  // Two lines inserted above: the markers move down with their text.
  v.dispatch({ changes: { from: 0, insert: "% one\n% two\n" } });
  expect(markersOf(v.state).map((m) => m.line)).toEqual([5, 6]);

  // A line deleted above: they move up.
  v.dispatch({ changes: { from: 0, to: "% one\n".length } });
  expect(markersOf(v.state).map((m) => m.line)).toEqual([4, 5]);

  // A new set replaces the old one.
  setMarkers(v, []);
  expect(markersOf(v.state)).toEqual([]);
  expect(v.dom.querySelector(".cm-errorLine")).toBeNull();
});

test("latex: markers past the end of the file are dropped", () => {
  const v = make("one\ntwo\n");
  setMarkers(v, [{ line: 40, severity: "error", message: "x" }]);
  expect(markersOf(v.state)).toEqual([]);
});

test("latex: Tab inserts indentation", () => {
  const v = make("\item one\n");
  v.dispatch({ selection: { anchor: 0 } });
  v.contentDOM.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", keyCode: 9, bubbles: true, cancelable: true }));
  expect(v.state.doc.toString()).toBe("  \item one\n");
});
