import { afterEach, expect, test, vi } from "vitest";
import { isFontAvailable } from "./fontCheck";

afterEach(() => vi.restoreAllMocks());

/** jsdom has no canvas: widths depend on the font string, as a browser's would for installed and missing fonts. */
function fakeCanvas(width: (font: string) => number) {
  const fonts: string[] = [];
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function () {
    const ctx = {
      font: "",
      measureText: () => {
        fonts.push(ctx.font);
        return { width: width(ctx.font) };
      },
    };
    return ctx as unknown as CanvasRenderingContext2D;
  } as never);
  return fonts;
}

test("font check: a font is available when its text width differs from a generic fallback's", () => {
  const fonts = fakeCanvas((f) => (f.includes('"Calibri"') ? 610 : f.includes("serif") ? 500 : 400));
  expect(isFontAvailable("Calibri")).toBe(true);
  expect(fonts.some((f) => f.includes("monospace"))).toBe(true);
});

test("font check: a missing font measures like both fallbacks", () => {
  const fonts = fakeCanvas((f) => (f.includes("serif") ? 500 : 400));
  expect(isFontAvailable("Nope Sans")).toBe(false);
  expect(fonts.some((f) => f.endsWith("monospace"))).toBe(true);
  expect(fonts.some((f) => f.endsWith("serif"))).toBe(true);
});

test("font check: a font as wide as monospace is still found by the serif comparison", () => {
  fakeCanvas((f) => (f.includes('"Mono Twin"') ? 400 : f.includes("serif") ? 500 : 400));
  expect(isFontAvailable("Mono Twin")).toBe(true);
});

test("font check: quotes in the name cannot break out of the font string", () => {
  const fonts = fakeCanvas(() => 400);
  isFontAvailable('Evil", serif');
  expect(fonts.every((f) => (f.match(/"/g) ?? []).length % 2 === 0)).toBe(true);
});
