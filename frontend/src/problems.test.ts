import { expect, test } from "vitest";
import type { Problem } from "./api/types";
import { project } from "./test/fixtures";
import { groupProblems, markersFor, nextProblem, rowAction, visibleProblems, type ActionHandlers } from "./problems";

const p = (over: Partial<Problem> = {}): Problem => ({
  severity: "error",
  category: "latex_error",
  file: "main.tex",
  line: 3,
  message: "Undefined control sequence.",
  raw_excerpt: "",
  detail: null,
  ...over,
});

const handlers = (): ActionHandlers & { calls: string[] } => {
  const calls: string[] = [];
  return {
    calls,
    install: (f) => calls.push(`install ${f}`),
    open: (f) => calls.push(`open ${f}`),
    trust: () => calls.push("trust"),
    retry: () => calls.push("retry"),
  };
};

test("groupProblems: files in order of first error, other problems after, typesetting last", () => {
  const groups = groupProblems([
    p({ severity: "warning", file: "a.tex", line: 1, category: "latex_warning" }),
    p({ file: "b.tex", line: 9 }),
    p({ severity: "warning", category: "overfull", file: "a.tex", line: 5 }),
    p({ file: "b.tex", line: 2 }),
    p({ severity: "warning", file: null, line: null, category: "miktex_auto_install_on" }),
  ]);
  expect(groups.map((g) => [g.file, g.typesetting, g.items.length])).toEqual([
    ["b.tex", false, 2],
    ["a.tex", false, 1],
    [null, false, 1],
    [null, true, 1],
  ]);
  expect(groups[0].items.map((i) => i.line)).toEqual([2, 9]);
});

test("visibleProblems: filters by severity", () => {
  const all = [p(), p({ severity: "warning" }), p({ severity: "info" })];
  expect(visibleProblems(all, { error: true, warning: true, info: false }).map((x) => x.severity)).toEqual(["error", "warning"]);
});

test("nextProblem: errors first, cycles both ways, skips rows without a line or in typesetting", () => {
  const w = p({ severity: "warning", file: "a.tex", line: 1 });
  const e1 = p({ file: "b.tex", line: 4 });
  const e2 = p({ file: "b.tex", line: 8 });
  const none = p({ file: null, line: null });
  const box = p({ severity: "warning", category: "overfull", file: "a.tex", line: 7 });
  const all = [w, none, e2, box, e1];
  expect(nextProblem(all, null, 1)).toBe(e1);
  expect(nextProblem(all, e1, 1)).toBe(e2);
  expect(nextProblem(all, e2, 1)).toBe(w);
  expect(nextProblem(all, w, 1)).toBe(e1);
  expect(nextProblem(all, e1, -1)).toBe(w);
  expect(nextProblem(all, null, -1)).toBe(w);
  expect(nextProblem([none], null, 1)).toBeNull();
});

test("markersFor: matches open files case-insensitively, keeps lines, leaves out typesetting and located-nowhere rows", () => {
  const out = markersFor(
    [
      p({ file: "Chapters/Intro.tex", line: 4, message: "bad" }),
      p({ file: "./main.tex", line: 2, severity: "warning", message: "w" }),
      p({ file: "main.tex", line: 9, category: "overfull", severity: "warning" }),
      p({ file: null, line: null }),
      p({ file: "other.tex", line: 1 }),
    ],
    ["chapters/intro.tex", "main.tex"],
  );
  expect(out).toEqual({
    "chapters/intro.tex": [{ line: 4, severity: "error", message: "bad" }],
    "main.tex": [{ line: 2, severity: "warning", message: "w" }],
  });
});

test("rowAction: only the 6.6 categories get an action", () => {
  const h = handlers();
  const pr = project();
  const ctx = { project: pr, bibFiles: ["refs.bib"], ...h };

  const pkg = rowAction(p({ category: "missing_package", detail: { file: "natbib.sty" } }), ctx);
  expect(pkg?.label).toBe("Install");
  pkg?.run();
  expect(h.calls).toEqual(["install natbib.sty"]);
  expect(rowAction(p({ category: "missing_package", detail: null }), ctx)).toBeNull();

  const cite = rowAction(p({ category: "undefined_citation", severity: "warning" }), ctx);
  expect(cite?.label).toBe("Open refs.bib");
  cite?.run();
  expect(rowAction(p({ category: "missing_bib" }), ctx)?.label).toBe("Open refs.bib");
  expect(h.calls).toEqual(["install natbib.sty", "open refs.bib"]);
  const many = rowAction(p({ category: "missing_bib" }), { ...ctx, bibFiles: ["a.bib", "b/c.bib"] });
  expect(many?.label).toBe("Open .bib file");
  expect(many?.choices?.map((c) => c.label)).toEqual(["a.bib", "b/c.bib"]);
  expect(rowAction(p({ category: "missing_bib" }), { ...ctx, bibFiles: [] })).toBeNull();

  for (const category of ["latexmkrc_not_run", "shell_escape_blocked"]) {
    expect(rowAction(p({ category }), ctx)?.label).toBe("Review and trust…");
  }
  expect(rowAction(p({ category: "locked_output" }), ctx)?.label).toBe("Retry");

  for (const category of ["latex_error", "fatal", "write_blocked", "miktex_auto_install_on", "overfull", "no_pdf", "font"]) {
    expect(rowAction(p({ category }), ctx)).toBeNull();
  }
});
