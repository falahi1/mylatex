import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Unmount first, then restore stubbed globals: an unmount-time request must not reach the real fetch.
// (vite.config.ts sets sequence.hooks "list" so this runs before a test file's own afterEach, not after.)
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// jsdom has no matchMedia: report "light, no preference" unless a test stubs it.
window.matchMedia ??= ((query: string) => ({
  matches: false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
})) as unknown as typeof window.matchMedia;

// jsdom has no layout for text ranges; CodeMirror measures them after a render (empty answers are enough here).
Range.prototype.getClientRects ??= () => [] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect ??= () => new DOMRect();
