import { afterEach, beforeEach, expect, test, vi } from "vitest";

/** Pages in the PDF each url names; pdf.js itself is replaced at the getDocument boundary. */
const counts: Record<string, number> = {};
const cleanup = vi.fn();
const cancel = vi.fn();
/** A test can swap this to control what render() returns for the next pages. */
let renderImpl: () => { promise: Promise<void>; cancel: () => void } = () => ({ promise: Promise.resolve(), cancel });
/** Text layers made so far, and what render() does for the next ones (a test can make it fail). */
const textLayers: { opts: { container: HTMLElement; viewport: { width: number } }; cancel: () => void }[] = [];
let textRenderImpl: () => Promise<void> = () => Promise.resolve();
/** A test can set this to make the next text layers throw while being made. */
let textThrows = false;
class FakeTextLayer {
  cancel = vi.fn();
  constructor(public opts: { container: HTMLElement; viewport: { width: number } }) {
    if (textThrows) throw new Error("no text layer");
    textLayers.push(this);
  }
  async render() {
    this.opts.container.appendChild(document.createElement("span"));
    await textRenderImpl();
  }
}
/** The text items of each page (by page number) of every PDF, as pdf.js's getTextContent gives them. */
let pageItems: Record<number, object[]> = {};
const textReads = vi.fn();
const textContent = (n: number) => ({ items: pageItems[n] ?? [], styles: { f1: { fontFamily: "serif", ascent: 0.8, descent: -0.2, vertical: false } }, lang: "en" });
const getDocument = vi.fn((opts: { url: string }) => {
  const numPages = counts[opts.url] ?? 1;
  const doc = {
    numPages,
    getPage: async (n: number) => ({
      getViewport: ({ scale }: { scale: number }) => ({
        width: 612 * scale,
        height: 792 * scale,
        scale,
        rotation: 0,
        rawDims: { pageWidth: 612, pageHeight: 792, pageX: 0, pageY: 0 },
        convertToViewportPoint: (x: number, y: number) => [x * scale, (792 - y) * scale],
      }),
      render: () => renderImpl(),
      getTextContent: async () => {
        textReads(n);
        return textContent(n);
      },
      streamTextContent: () => textContent(n),
      cleanup,
    }),
    destroy: vi.fn(async () => {}),
  };
  return { promise: Promise.resolve(doc), destroy: vi.fn(async () => {}) };
});
/** The TextLayer the viewer gets: the fake, or pdf.js's own for the tests of how highlights map onto it. */
let TextLayerImpl: unknown = FakeTextLayer;
vi.mock("pdfjs-dist", () => ({ getDocument: (o: { url: string }) => getDocument(o), GlobalWorkerOptions: {}, get TextLayer() { return TextLayerImpl; } }));

import { findMatches } from "./search";
import { createViewer } from "./viewer";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

beforeEach(() => {
  getDocument.mockClear();
  cleanup.mockClear();
  cancel.mockClear();
  counts["a.pdf"] = 10;
  counts["b.pdf"] = 10;
  counts["short.pdf"] = 3;
  renderImpl = () => ({ promise: Promise.resolve(), cancel });
  textLayers.length = 0;
  textRenderImpl = () => Promise.resolve();
  textThrows = false;
  pageItems = {};
  textReads.mockClear();
  TextLayerImpl = FakeTextLayer;
});

test("pdf viewer keeps page and zoom across reloads", async () => {
  const v = createViewer(document.createElement("div"));
  await v.load("a.pdf");
  expect(v.pages).toBe(10);
  v.setPage(4);
  v.setZoom(150);
  await v.load("b.pdf");
  expect(v.page).toBe(4);
  expect(v.zoom).toBe(150);
  expect(v.pages).toBe(10);
});

test("pdf viewer clamps to the last page when the new PDF is shorter", async () => {
  const v = createViewer(document.createElement("div"));
  await v.load("a.pdf");
  v.setPage(8);
  await v.load("short.pdf");
  expect(v.pages).toBe(3);
  expect(v.page).toBe(3);
  v.setPage(99);
  expect(v.page).toBe(3);
  v.setPage(0);
  expect(v.page).toBe(1);
});

test("pdf viewer releases pages far from the view and keeps no settled tasks", async () => {
  counts["long.pdf"] = 100;
  const box = document.createElement("div");
  // jsdom has no layout: page n sits at (n - 1) * 1000 px and is 900 px tall; the view is 800 px tall.
  const page = (el: HTMLElement) => Number(el.dataset.page);
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? (page(this) - 1) * 1000 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? 900 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => 800);
  const v = createViewer(box, 100);
  await v.load("long.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] canvas')).not.toBeNull());
  box.scrollTop = 80000; // page 81
  box.dispatchEvent(new Event("scroll"));
  await vi.waitFor(() => expect(box.querySelector('[data-page="81"] canvas')).not.toBeNull());
  expect(box.querySelector('[data-page="1"] canvas')).toBeNull();
  expect(cleanup).toHaveBeenCalled();
  expect(box.querySelectorAll("canvas").length).toBeLessThan(15);
  // The rendered pages had finished, so releasing them cancelled nothing.
  expect(cancel).not.toHaveBeenCalled();
});

test("pdf viewer destroys the loading task when the first page cannot be read", async () => {
  const destroy = vi.fn(async () => {});
  getDocument.mockReturnValueOnce({
    promise: Promise.resolve({ numPages: 1, getPage: async () => Promise.reject(new Error("bad pdf")), destroy: async () => {} }),
    destroy,
  } as never);
  const v = createViewer(document.createElement("div"));
  await expect(v.load("x.pdf")).rejects.toThrow("bad pdf");
  expect(destroy).toHaveBeenCalled();
});

test("pdf viewer starts at the given zoom and one placeholder per page", async () => {
  const box = document.createElement("div");
  const v = createViewer(box, "fit-page");
  expect(v.zoom).toBe("fit-page");
  await v.load("a.pdf");
  expect(box.querySelectorAll("[data-page]")).toHaveLength(10);
  v.setZoom("fit-width");
  expect(v.zoom).toBe("fit-width");
});

/**
 * jsdom has no layout: stub it from the placeholders' own style (which layout() sets from the zoom), so pages
 * grow when zoomed. Page n sits below n - 1 pages and 12 px gaps; the view is 800 px tall.
 */
function stubGeometry() {
  const height = (el: HTMLElement) => parseFloat(el.style.height) || 0;
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? 12 + (Number(this.dataset.page) - 1) * (height(this) + 12) : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? height(this) : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => 800);
}

/** Scrolls so that `fraction` of page `n` is above the top edge of the view. */
function scrollIntoPage(box: HTMLElement, n: number, fraction: number) {
  const el = box.querySelector<HTMLElement>(`[data-page="${n}"]`)!;
  box.scrollTop = el.offsetTop - 12 + fraction * (el.offsetHeight + 12);
  box.dispatchEvent(new Event("scroll"));
}

function expectPoint(box: HTMLElement, n: number, fraction: number) {
  const el = box.querySelector<HTMLElement>(`[data-page="${n}"]`)!;
  expect(Math.abs(box.scrollTop - (el.offsetTop - 12 + fraction * (el.offsetHeight + 12)))).toBeLessThan(2);
}

test("pdf viewer keeps the point at the top of the view when zooming", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  scrollIntoPage(box, 5, 0.4);
  expect(v.page).toBe(5);
  v.setZoom(200);
  expectPoint(box, 5, 0.4);
  expect(v.page).toBe(5);
});

test("pdf viewer keeps the point at the top across consecutive zooms", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  scrollIntoPage(box, 5, 0.4);
  v.setZoom(200);
  v.setZoom(300);
  expectPoint(box, 5, 0.4);
  expect(v.page).toBe(5);
});

test("pdf viewer keeps the place when a fit zoom follows a resize", async () => {
  stubGeometry();
  let resized: () => void = () => {};
  vi.stubGlobal("ResizeObserver", class {
    constructor(cb: () => void) {
      resized = cb;
    }
    observe() {}
    disconnect() {}
  });
  const box = document.createElement("div");
  let width = 600;
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => width);
  const v = createViewer(box, "fit-width");
  await v.load("a.pdf");
  scrollIntoPage(box, 5, 0.4);
  width = 1200; // the pane gets wider, so the pages get taller
  resized();
  expectPoint(box, 5, 0.4);
  expect(v.page).toBe(5);
});

test("pdf viewer: zooming during a render draws each page once", async () => {
  stubGeometry();
  const first = { cancel: vi.fn(), resolve: () => {} };
  let calls = 0;
  renderImpl = () => {
    if (calls++ > 0) return { promise: Promise.resolve(), cancel };
    return { promise: new Promise<void>((r) => (first.resolve = r)), cancel: first.cancel };
  };
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(calls).toBeGreaterThan(0)); // page 1 is rendering, not yet finished
  v.setZoom(200);
  expect(first.cancel).toHaveBeenCalledTimes(1);
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] canvas')).not.toBeNull());
  const drawn = box.querySelector('[data-page="1"] canvas');
  first.resolve(); // the cancelled render settles late
  await new Promise((r) => setTimeout(r, 0));
  expect(box.querySelector('[data-page="1"] canvas')).toBe(drawn); // a stale canvas did not replace it
  expect(first.cancel).toHaveBeenCalledTimes(1);
});

test("pdf viewer gives each rendered page a text layer over its canvas", async () => {
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer')).not.toBeNull());
  const el = box.querySelector<HTMLElement>('[data-page="1"]')!;
  const layer = el.querySelector<HTMLElement>(".textLayer")!;
  expect(layer.parentElement).toBe(el);
  expect(layer.previousElementSibling?.tagName).toBe("CANVAS");
  expect(el.style.position).toBe("relative");
  expect(el.style.getPropertyValue("--total-scale-factor")).not.toBe("");
});

test("pdf viewer releases a page's text layer with its canvas", async () => {
  counts["long.pdf"] = 100;
  const box = document.createElement("div");
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? (Number(this.dataset.page) - 1) * 1000 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? 900 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => 800);
  const v = createViewer(box, 100);
  await v.load("long.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer')).not.toBeNull());
  const first = textLayers[0];
  box.scrollTop = 80000; // page 81
  box.dispatchEvent(new Event("scroll"));
  await vi.waitFor(() => expect(box.querySelector('[data-page="81"] .textLayer')).not.toBeNull());
  expect(box.querySelector('[data-page="1"] .textLayer')).toBeNull();
  expect(first.cancel).toHaveBeenCalled();
  expect(box.querySelectorAll(".textLayer").length).toBeLessThan(15);
});

test("pdf viewer: a text layer that fails keeps the page's canvas", async () => {
  textRenderImpl = () => Promise.reject(new Error("no text"));
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(textLayers.length).toBeGreaterThan(0));
  await new Promise((r) => setTimeout(r, 0));
  expect(box.querySelector('[data-page="1"] canvas')).not.toBeNull();
  expect(box.querySelector('[data-page="1"] .textLayer')).toBeNull();
});

test("pdf viewer: a text layer that throws while being made keeps the page's canvas", async () => {
  textThrows = true;
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] canvas')).not.toBeNull());
  const drawn = box.querySelector('[data-page="1"] canvas');
  await new Promise((r) => setTimeout(r, 0));
  expect(box.querySelector('[data-page="1"] .textLayer')).toBeNull();
  box.dispatchEvent(new Event("scroll")); // the page counts as drawn: it is not drawn again
  await new Promise((r) => setTimeout(r, 0));
  expect(box.querySelector('[data-page="1"] canvas')).toBe(drawn);
});

test("pdf viewer: a text layer is marked while a selection is made in it, as pdf.js does", async () => {
  const box = document.createElement("div");
  document.body.appendChild(box);
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer .endOfContent')).not.toBeNull());
  const layer = box.querySelector<HTMLElement>('[data-page="1"] .textLayer')!;
  expect(layer.lastElementChild?.className).toBe("endOfContent");
  layer.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
  expect(layer.classList.contains("selecting")).toBe(true);
  document.dispatchEvent(new Event("pointerup"));
  expect(layer.classList.contains("selecting")).toBe(false);
  v.destroy();
  box.remove();
});

test("pdf viewer: zooming rebuilds the text layers at the new scale", async () => {
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer')).not.toBeNull());
  const before = textLayers.length;
  expect(textLayers[before - 1].opts.viewport.width).toBeCloseTo(612 * (96 / 72));
  v.setZoom(200);
  await vi.waitFor(() => expect(textLayers.length).toBeGreaterThan(before));
  expect(textLayers[0].cancel).toHaveBeenCalled();
  expect(textLayers[textLayers.length - 1].opts.viewport.width).toBeCloseTo(612 * 2 * (96 / 72));
});

/** Gives each page placeholder a client rectangle from its layout style; page n starts at y = 12 + (n-1)(h+12), x = 50. */
function stubRects(box: HTMLElement) {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (!this.dataset.page) return new DOMRect(0, 0, 0, 0);
    const w = parseFloat(this.style.width), h = parseFloat(this.style.height);
    return new DOMRect(50, 12 + (Number(this.dataset.page) - 1) * (h + 12) - box.scrollTop, w, h);
  });
}

test("pointAt gives PDF points at 50, 100 and 200 % and fit width", async () => {
  stubGeometry();
  const box = document.createElement("div");
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => 612 * (96 / 72) + 24); // fit width = 100 %
  stubRects(box);
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  for (const [zoom, perPoint] of [[50, 0.5], [100, 1], [200, 2], ["fit-width", 1]] as const) {
    v.setZoom(zoom);
    const s = (96 / 72) * perPoint;
    const top = 12 + 792 * s + 12; // page 2's top
    const p = v.pointAt(50 + 72 * s, top + 144 * s)!;
    expect(p.page).toBe(2);
    expect(p.x).toBeCloseTo(72);
    expect(p.y).toBeCloseTo(144);
  }
});

test("pointAt is null in the gap between pages and outside them", async () => {
  stubGeometry();
  const box = document.createElement("div");
  stubRects(box);
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  const h = 792 * (96 / 72);
  expect(v.pointAt(100, 12 + h + 6)).toBeNull();
  expect(v.pointAt(10, 100)).toBeNull();
});

const SHOWN = [{ x: 100, y: 200, w: 50, h: 10 }];

test("showBoxes scrolls the box's page into view and draws one overlay per box", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  v.showBoxes(3, [...SHOWN, { x: 10, y: 20, w: 5, h: 5 }]);
  const el = box.querySelector<HTMLElement>('[data-page="3"]')!;
  expect(el.querySelectorAll(".syncBox")).toHaveLength(2);
  const mid = (200 + 5) * (96 / 72);
  expect(box.scrollTop).toBeCloseTo(el.offsetTop + mid - 400);
  await vi.waitFor(() => expect(el.querySelector("canvas")).not.toBeNull());
  expect(el.querySelectorAll(".syncBox")).toHaveLength(2); // the render did not wipe them
});

test("the overlay takes no pointer events and is gone after 2 s", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  try {
    stubGeometry();
    const box = document.createElement("div");
    const v = createViewer(box, 100);
    await v.load("a.pdf");
    v.showBoxes(1, SHOWN);
    const b = box.querySelector<HTMLElement>(".syncBox")!;
    expect(b.parentElement).toBe(box.querySelector('[data-page="1"]')); // beside the text layer, not inside it
    expect(b.closest(".textLayer")).toBeNull();
    expect(b.style.pointerEvents).toBe("none");
    vi.advanceTimersByTime(1999);
    expect(box.querySelector(".syncBox")).not.toBeNull();
    vi.advanceTimersByTime(2);
    expect(box.querySelector(".syncBox")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

test("the overlay comes back when its page is re-rendered within the 2 s", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  v.showBoxes(1, SHOWN);
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer')).not.toBeNull());
  v.setZoom(200);
  const el = box.querySelector<HTMLElement>('[data-page="1"]')!;
  expect(el.querySelectorAll(".syncBox")).toHaveLength(1);
  await vi.waitFor(() => expect(el.querySelector(".textLayer")).not.toBeNull());
  expect(el.querySelectorAll(".syncBox")).toHaveLength(1);
});

test("under reduced motion the overlay has no animation", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  v.showBoxes(1, SHOWN);
  expect(box.querySelector(".syncBox")!.classList.contains("still")).toBe(false);
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("reduce") }));
  v.showBoxes(1, SHOWN);
  expect(box.querySelector(".syncBox")!.classList.contains("still")).toBe(true);
});

test("showBoxes updates the page number and tells subscribers", async () => {
  stubGeometry();
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  const cb = vi.fn();
  v.subscribe(cb);
  v.showBoxes(3, SHOWN);
  expect(cb).toHaveBeenCalled();
  // The box is centred in an 800 px view, so the top edge is still inside page 2: the page the toolbar shows
  // is the page at the top edge, as when scrolling by hand.
  expect(v.page).toBe(2);
});

test("the overlay survives its page being released and drawn again within the 2 s", async () => {
  counts["long.pdf"] = 100;
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? (Number(this.dataset.page) - 1) * 1000 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? 900 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => 800);
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("long.pdf");
  const el = box.querySelector<HTMLElement>('[data-page="1"]')!;
  await vi.waitFor(() => expect(el.querySelector("canvas")).not.toBeNull());
  v.showBoxes(1, SHOWN);
  box.scrollTop = 80000;
  box.dispatchEvent(new Event("scroll"));
  await vi.waitFor(() => expect(el.querySelector("canvas")).toBeNull()); // released
  expect(el.querySelectorAll(".syncBox")).toHaveLength(1);
  box.scrollTop = 0;
  box.dispatchEvent(new Event("scroll"));
  await vi.waitFor(() => expect(el.querySelector(".textLayer")).not.toBeNull()); // drawn again
  expect(el.querySelectorAll(".syncBox")).toHaveLength(1);
});

test("a redraw carries the fade on from the time already elapsed", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  try {
    stubGeometry();
    const box = document.createElement("div");
    const v = createViewer(box, 100);
    await v.load("a.pdf");
    v.showBoxes(1, SHOWN);
    vi.advanceTimersByTime(1500);
    v.setZoom(200);
    expect(box.querySelector<HTMLElement>(".syncBox")!.style.animationDelay).toBe("-1500ms");
  } finally {
    vi.useRealTimers();
  }
});

/** A text item as pdf.js gives it, 10 pt high, its baseline `y` points above the page's bottom. */
const item = (str: string, y: number, hasEOL = false) => ({ str, dir: "ltr", width: str.length * 5, height: 10, transform: [10, 0, 0, 10, 72, y], fontName: "f1", hasEOL });

/** pdf.js's own TextLayer, which builds the spans the highlights must land on (jsdom lacks a canvas: measuring is stubbed). */
async function useRealTextLayer() {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation((() => ({
    font: "",
    measureText: (t: string) => ({ width: t.length * 5, fontBoundingBoxAscent: 8, fontBoundingBoxDescent: 2 }),
  })) as never);
  const quiet = vi.spyOn(console, "warn").mockImplementation(() => {}); // "use the legacy build in Node.js"
  const real = await vi.importActual<typeof import("pdfjs-dist")>("pdfjs-dist");
  quiet.mockRestore();
  TextLayerImpl = real.TextLayer;
}

/** The Custom Highlight API, which jsdom lacks: a highlight is a set of ranges in a registry. */
function stubHighlights() {
  const registry = new Map<string, Set<Range>>();
  vi.stubGlobal("Highlight", class extends Set<Range> {});
  vi.stubGlobal("CSS", { highlights: registry });
  return (name: string) => [...(registry.get(name) ?? [])].map((r) => r.toString());
}

/** Page n at (n - 1) * 1000 px, 900 px tall; an 800 px view. */
function stubTallPages() {
  vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? (Number(this.dataset.page) - 1) * 1000 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
    return this.dataset.page ? 900 : 0;
  });
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(() => 800);
}

test("pageTexts reads each page's text once per loaded PDF, a line break ending its item", async () => {
  pageItems = { 1: [item("Hello ", 700), item("", 0, true), item("world", 680, true)], 3: [item("three", 700)] };
  counts["short.pdf"] = 3;
  const v = createViewer(document.createElement("div"), 100);
  await v.load("short.pdf");
  expect(await v.pageTexts()).toEqual([["Hello ", "\n", "world\n"], [], ["three"]]);
  await v.pageTexts();
  expect(textReads).toHaveBeenCalledTimes(3);
  await v.load("short.pdf");
  await v.pageTexts();
  expect(textReads).toHaveBeenCalledTimes(6);
});

test("highlights are drawn on a page rendered after setMatches, and text selection still works over them", async () => {
  await useRealTextLayer();
  const marked = stubHighlights();
  counts["long.pdf"] = 100;
  stubTallPages();
  // As pdf.js gives them: an empty item that only ends a line, and a line break after "PDF text".
  pageItems = { 49: [item("A PDF here", 700)], 50: [item("Search the ", 700), item("", 0, true), item("PDF text", 680, true), item("more", 660)] };
  const box = document.createElement("div");
  document.body.appendChild(box);
  const v = createViewer(box, 100);
  await v.load("long.pdf");
  await vi.waitFor(() => expect(box.querySelector('[data-page="1"] .textLayer .endOfContent')).not.toBeNull());
  const matches = findMatches(await v.pageTexts(), "the pdf");
  expect(matches).toEqual([{ page: 50, start: { item: 0, offset: 7 }, end: { item: 2, offset: 3 } }]);
  const all = [{ page: 49, start: { item: 0, offset: 2 }, end: { item: 0, offset: 5 } }, ...matches];

  v.setMatches(all, 1);
  // Pages 49 and 50 are not drawn yet; the view moved so the current match (its item's middle, 87 pt down the
  // page) is in the middle.
  expect(marked("pdf-search")).toEqual([]);
  expect(marked("pdf-search-current")).toEqual([]);
  expect(box.scrollTop).toBeCloseTo(49000 + 87 * (96 / 72) - 400);
  expect(v.page).toBe(49);
  await vi.waitFor(() => expect(marked("pdf-search-current")).toEqual(["the PDF"]));
  await vi.waitFor(() => expect(marked("pdf-search")).toEqual(["PDF"]));

  // The ranges sit on pdf.js's own spans, which are left as they were: selection still works over them.
  const layer = box.querySelector<HTMLElement>('[data-page="50"] .textLayer')!;
  expect([...layer.children].map((c) => c.tagName)).toEqual(["SPAN", "BR", "SPAN", "BR", "SPAN", "DIV"]);
  const [range] = (globalThis as unknown as { CSS: { highlights: Map<string, Set<Range>> } }).CSS.highlights.get("pdf-search-current")!;
  expect(range.startContainer.parentElement).toBe(layer.children[0]);
  expect(range.endContainer.parentElement).toBe(layer.children[2]);
  const selection = document.getSelection()!;
  selection.selectAllChildren(layer);
  expect(selection.toString()).toContain("Search the PDF text");
  layer.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
  expect(layer.classList.contains("selecting")).toBe(true);
  selection.removeAllRanges();

  // Moving to the other match swaps which one is stronger.
  v.setMatches(all, 0);
  expect(marked("pdf-search-current")).toEqual(["PDF"]);
  expect(marked("pdf-search")).toEqual(["the PDF"]);
  v.destroy();
  box.remove();
});

test("highlights come back when their page is drawn again, and clearMatches or a new PDF removes them", async () => {
  await useRealTextLayer();
  const marked = stubHighlights();
  pageItems = { 1: [item("one cat", 700)] };
  const box = document.createElement("div");
  document.body.appendChild(box);
  const v = createViewer(box, 100);
  await v.load("a.pdf");
  const matches = findMatches(await v.pageTexts(), "cat");
  v.setMatches(matches, 0);
  await vi.waitFor(() => expect(marked("pdf-search-current")).toEqual(["cat"]));
  v.setZoom(200); // the page's text layer is made again
  expect(marked("pdf-search-current")).toEqual([]);
  await vi.waitFor(() => expect(marked("pdf-search-current")).toEqual(["cat"]));
  v.clearMatches();
  expect(marked("pdf-search-current")).toEqual([]);
  v.setMatches(matches, 0);
  await v.load("b.pdf");
  expect(marked("pdf-search-current")).toEqual([]);
  expect(marked("pdf-search")).toEqual([]);
  v.destroy();
  box.remove();
});

test("without the Highlight API setMatches still scrolls to the current match", async () => {
  counts["long.pdf"] = 100;
  stubTallPages();
  pageItems = { 20: [item("cat", 700)] };
  const box = document.createElement("div");
  const v = createViewer(box, 100);
  await v.load("long.pdf");
  v.setMatches(findMatches(await v.pageTexts(), "cat"), 0);
  expect(box.scrollTop).toBeCloseTo(19000 + 87 * (96 / 72) - 400);
});
