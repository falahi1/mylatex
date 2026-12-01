import css from "./tokens.css?raw";
import { describe, expect, it } from "vitest";
import { AGENT_TINT_PERCENT, TOKENS, type TokenName } from "./tokens";

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function ratio(fg: string, bg: string): number {
  const [a, b] = [luminance(fg), luminance(bg)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
}

const TEXT: TokenName[] = [
  "text-primary", "text-secondary", "text-tertiary", "accent-text",
  "error", "warning", "success", "info",
];
const GROUNDS: TokenName[] = ["bg-app", "bg-panel", "bg-editor", "bg-elevated", "bg-selected", "bg-hover"];
const SYNTAX: TokenName[] = ["syntax-command", "syntax-argument", "syntax-math", "syntax-comment"];
const SYNTAX_GROUNDS: TokenName[] = ["bg-editor", "diff-add", "diff-del"];

describe("contrast: every text pair passes AA in both themes", () => {
  for (const theme of ["light", "dark"] as const) {
    const t = TOKENS[theme];

    it(`${theme}: text tokens on grounds`, () => {
      for (const fg of TEXT) for (const bg of GROUNDS) {
        expect(ratio(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    });
    it(`${theme}: syntax tokens on editor and diff grounds`, () => {
      for (const fg of SYNTAX) for (const bg of SYNTAX_GROUNDS) {
        expect(ratio(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    });
    it(`${theme}: label on accent, accent-hover and error-strong`, () => {
      for (const bg of ["accent", "accent-hover", "error-strong"] as TokenName[]) {
        expect(ratio(t["text-on-accent"], t[bg]), bg).toBeGreaterThanOrEqual(4.5);
      }
    });
    it(`${theme}: text-primary on status backgrounds`, () => {
      for (const bg of ["error-bg", "warning-bg", "info-bg"] as TokenName[]) {
        expect(ratio(t["text-primary"], t[bg]), bg).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
});

// WCAG 1.4.11 non-text contrast: where a border is what identifies a control (inputs, selects, the scope toggle,
// switch tracks), it uses border-control and is at least 3:1 against the grounds controls sit on. border-strong and
// border-subtle are for chrome that doesn't identify a control (dialogs, menus, rows, dividers, filled buttons).
describe("non-text contrast: control borders pass 3:1 in both themes", () => {
  const CONTROL_GROUNDS: TokenName[] = ["bg-app", "bg-panel", "bg-editor", "bg-elevated"];
  for (const theme of ["light", "dark"] as const) {
    const t = TOKENS[theme];
    it(`${theme}: border-control on the grounds controls sit on`, () => {
      for (const bg of CONTROL_GROUNDS) {
        expect(ratio(t["border-control"], t[bg]), `border-control on ${bg}`).toBeGreaterThanOrEqual(3);
      }
    });
    it(`${theme}: focus ring on the grounds controls sit on`, () => {
      for (const bg of CONTROL_GROUNDS) {
        expect(ratio(t["focus"], t[bg]), `focus on ${bg}`).toBeGreaterThanOrEqual(3);
      }
    });
  }
});

/** color-mix(in srgb, fg p, bg): how the agent tint is drawn (AGENT_TINT_PERCENT). */
function mix(fg: string, bg: string, percent: number): string {
  const ch = (h: string, i: number) => parseInt(h.slice(i, i + 2), 16);
  return "#" + [1, 3, 5].map((i) => Math.round((ch(fg, i) * percent + ch(bg, i) * (100 - percent)) / 100).toString(16).padStart(2, "0")).join("");
}

describe("agent colour tokens pass AA", () => {
  const AGENTS: TokenName[] = ["agent-claude", "agent-codex", "agent-gemini", "agent-other"];
  for (const theme of ["light", "dark"] as const) {
    const t = TOKENS[theme];
    it(`${theme}: as text on the editor and the tab bar, and on their own tint`, () => {
      for (const a of AGENTS) {
        const tint = mix(t[a], t["bg-editor"], AGENT_TINT_PERCENT);
        for (const [bg, ground] of [["bg-editor", t["bg-editor"]], ["bg-panel", t["bg-panel"]], ["tint", tint]]) {
          expect(ratio(t[a], ground), `${a} on ${bg}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    });
    it(`${theme}: text-primary on each agent's tint`, () => {
      for (const a of AGENTS) {
        expect(ratio(t["text-primary"], mix(t[a], t["bg-editor"], AGENT_TINT_PERCENT)), a).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
  it("the tint is drawn with the tested percentage", async () => {
    const fsName = "node:fs";
    const fs = (await import(/* @vite-ignore */ fsName)) as { readFileSync: (p: string, enc: string) => string };
    const marks = fs.readFileSync("src/agent/marks.ts", "utf8");
    expect(marks).toMatch(/color-mix\(in srgb, \$\{colour\} \$\{AGENT_TINT_PERCENT\}%, var\(--bg-editor\)\)/);
  });
});

describe("tokens.css matches TOKENS", () => {
  const block = (open: string) => {
    const start = css.indexOf(open + " {");
    return css.slice(start, css.indexOf("}", start));
  };
  for (const [theme, open] of [["light", ":root"], ["dark", ":root.dark"]] as const) {
    it(theme, () => {
      const body = block(open);
      for (const [name, value] of Object.entries(TOKENS[theme])) {
        expect(body, name).toContain(`--${name}: ${value};`);
      }
    });
  }
});

// Text placed on the accent (Compile's shortcut hint) must use the label colour, not text-secondary (1.2:1 / 1.9:1).
describe("contrast: text inside the primary Compile button", () => {
  it("the shortcut hint uses text-on-accent", async () => {
    // The stylesheet's source text (the test runs from the frontend folder); no node types in the app's tsconfig.
    const fsName = "node:fs";
    const fs = (await import(/* @vite-ignore */ fsName)) as { readFileSync: (p: string, enc: string) => string };
    const topBar = fs.readFileSync("src/screens/editor/TopBar.module.css", "utf8");
    const rule = topBar.match(/\.compileMain \.hint\s*\{([^}]*)\}/)?.[1] ?? "";
    expect(rule).toContain("color: var(--text-on-accent)");
  });
});
