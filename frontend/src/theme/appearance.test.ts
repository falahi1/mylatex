import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyAppearance } from "./appearance";
import { FONT_CHOICES, fontStack } from "./fonts";

type Listener = (e: { matches: boolean }) => void;

function stubMatchMedia(initial: boolean) {
  const listeners = new Set<Listener>();
  const mql = {
    matches: initial,
    addEventListener: (_: string, l: Listener) => listeners.add(l),
    removeEventListener: (_: string, l: Listener) => listeners.delete(l),
  };
  vi.stubGlobal("matchMedia", () => mql);
  return {
    listeners,
    set(matches: boolean) {
      mql.matches = matches;
      listeners.forEach((l) => l({ matches }));
    },
  };
}

const base = { theme: "system" as const, uiFont: "IBM Plex Sans", uiScale: 100, codeFont: "IBM Plex Mono", codeSize: 13 };

describe("appearance", () => {
  let root: HTMLElement;
  beforeEach(() => { root = document.createElement("html"); });
  afterEach(() => vi.unstubAllGlobals());

  it("system theme follows prefers-color-scheme and its changes", () => {
    const mm = stubMatchMedia(true);
    applyAppearance(base, root);
    expect(root.classList.contains("dark")).toBe(true);
    mm.set(false);
    expect(root.classList.contains("dark")).toBe(false);
    mm.set(true);
    expect(root.classList.contains("dark")).toBe(true);
    applyAppearance({ ...base, theme: "light" }, root);
    expect(mm.listeners.size).toBe(0);
    mm.set(true);
    expect(root.classList.contains("dark")).toBe(false);
  });

  it("explicit themes and scale/size variables", () => {
    stubMatchMedia(false);
    applyAppearance({ ...base, theme: "dark", uiScale: 125, codeSize: 15 }, root);
    expect(root.classList.contains("dark")).toBe(true);
    expect(root.style.getPropertyValue("zoom")).toBe("1.25");
    expect(root.style.getPropertyValue("--code-size")).toBe("15px");
    expect(root.style.getPropertyValue("--font-ui")).toBe(fontStack("IBM Plex Sans", "ui"));
    expect(root.style.getPropertyValue("--font-code")).toBe(fontStack("IBM Plex Mono", "code"));
  });

  it("unknown font name falls back to the default stack", () => {
    expect(FONT_CHOICES.ui).not.toContain("My Odd Font");
    expect(fontStack("My Odd Font", "ui")).toBe('"My Odd Font", "IBM Plex Sans", sans-serif');
    expect(fontStack("My Odd Font", "code")).toBe('"My Odd Font", "IBM Plex Mono", monospace');
  });

  it("FONT_CHOICES order follows the spec", () => {
    expect(FONT_CHOICES.ui[0]).toBe("IBM Plex Sans");
    expect(FONT_CHOICES.code[0]).toBe("IBM Plex Mono");
    expect(FONT_CHOICES.ui).toHaveLength(8);
    expect(FONT_CHOICES.code).toHaveLength(6);
  });
});
