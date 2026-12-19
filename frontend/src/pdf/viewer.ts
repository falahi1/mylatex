import { getDocument, GlobalWorkerOptions, TextLayer, type PDFDocumentLoadingTask, type PDFDocumentProxy, type PDFPageProxy, type RenderTask } from "pdfjs-dist";
import type { SyncBox } from "../api/types";
import "./textLayer.css";

// The worker is a Vite asset served from our own origin (CSP: worker-src 'self').
GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();

export type Zoom = "fit-width" | "fit-page" | number;

export interface Viewer {
  readonly page: number;
  readonly pages: number;
  readonly zoom: Zoom;
  /** The zoom as a percentage (100 = 96 dpi), whatever mode is set. */
  readonly percent: number;
  /** Opens the PDF; keeps the page and zoom, clamping the page to the new page count. */
  load(url: string): Promise<void>;
  setPage(n: number): void;
  setZoom(z: Zoom): void;
  /** The PDF point under a client position (points from the page's top-left), or null outside every page. */
  pointAt(clientX: number, clientY: number): { page: number; x: number; y: number } | null;
  /** Scrolls the first box to the middle of the view and outlines the boxes for 2 s (kept across re-renders). */
  showBoxes(page: number, boxes: SyncBox[]): void;
  /** Called when page, pages or zoom change. Returns the function that stops it. */
  subscribe(cb: () => void): () => void;
  destroy(): void;
}

/** pdf.js scale 1 is 72 dpi; 100 % is a CSS inch of 96 px. */
const CSS_PER_POINT = 96 / 72;
const GAP_PX = 12;
/** Pages this far (px) outside the visible area are rendered too. */
const MARGIN_PX = 600;
/** Pages further than this many viewport heights beyond the margin are released. */
const EVICT_VIEWPORTS = 3;
/** How long Show in PDF boxes stay. */
const BOX_MS = 2000;

/**
 * A continuous, single-scroll view of the PDF in `container`: one placeholder per page, a canvas rendered
 * for the pages near the visible area, with a transparent text layer over it so the text can be selected and
 * copied. Searching the text is not offered.
 */
export function createViewer(container: HTMLElement, initialZoom: Zoom = "fit-width"): Viewer {
  let doc: PDFDocumentProxy | null = null;
  let docTask: PDFDocumentLoadingTask | null = null; // closing it releases the document and its worker data
  let pages = 0;
  let page = 1;
  let zoom: Zoom = initialZoom;
  let size = { w: 612, h: 792 }; // page 1 in points; every placeholder uses it until its page is rendered
  let els: HTMLDivElement[] = [];
  let rendered = new Set<number>();
  /** Render tasks still running, by page; a settled task leaves. */
  let tasks = new Map<number, RenderTask>();
  /** Text layers still on a page, by page; they are cancelled with the canvas. */
  let texts = new Map<number, TextLayer>();
  /** Each finished text layer and its end-of-content block (see addTextLayer). */
  let ends = new Map<HTMLDivElement, HTMLDivElement>();
  /** Pages whose data is held (for cleanup when they are released). */
  let held = new Map<number, PDFPageProxy>();
  let generation = 0; // bumped when what is on screen is no longer valid
  let loads = 0;
  let programmaticTop = -1;
  const listeners = new Set<() => void>();
  /** The boxes being shown, and the timer that removes them. */
  let shown: { page: number; boxes: SyncBox[]; at: number } | null = null;
  let shownTimer: ReturnType<typeof setTimeout> | undefined;

  container.style.position = "relative";
  container.style.overflowY = "auto";
  const notify = () => listeners.forEach((cb) => cb());

  function scale() {
    if (typeof zoom === "number") return (zoom / 100) * CSS_PER_POINT;
    const w = container.clientWidth - 2 * GAP_PX;
    const h = container.clientHeight - 2 * GAP_PX;
    if (w <= 0) return CSS_PER_POINT;
    const byWidth = w / size.w;
    return zoom === "fit-width" || h <= 0 ? byWidth : Math.min(byWidth, h / size.h);
  }

  const percent = () => Math.round((scale() / CSS_PER_POINT) * 100);

  function layout() {
    const s = scale();
    for (const el of els) {
      el.style.width = `${size.w * s}px`;
      el.style.height = `${size.h * s}px`;
    }
  }

  /** Puts the shown boxes (if any) on their page; they sit after the canvas and text layer, taking no pointer events. */
  function drawBoxes() {
    const el = shown && els[shown.page - 1];
    if (!shown || !el) return;
    el.querySelectorAll(".syncBox").forEach((b) => b.remove());
    el.style.position = "relative";
    const still = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
    for (const b of shown.boxes) {
      const box = document.createElement("div");
      box.className = still ? "syncBox still" : "syncBox";
      box.style.pointerEvents = "none";
      box.style.animationDelay = `-${Date.now() - shown.at}ms`; // a redraw carries on the fade, not restarts it
      box.style.left = `${(b.x / size.w) * 100}%`;
      box.style.top = `${(b.y / size.h) * 100}%`;
      box.style.width = `${(b.w / size.w) * 100}%`;
      box.style.height = `${(b.h / size.h) * 100}%`;
      el.appendChild(box);
    }
  }

  function clearBoxes() {
    clearTimeout(shownTimer);
    shown = null;
    els.forEach((el) => el.querySelectorAll(".syncBox").forEach((b) => b.remove()));
  }

  function clearRendered() {
    generation++;
    tasks.forEach((t) => t.cancel());
    tasks = new Map();
    texts.forEach((t) => t.cancel());
    texts = new Map();
    ends = new Map();
    held.forEach((p) => p.cleanup());
    held = new Map();
    rendered = new Set();
    els.forEach((el) => el.replaceChildren());
    drawBoxes();
  }

  async function renderPage(n: number) {
    if (!doc || rendered.has(n)) return;
    rendered.add(n);
    const gen = generation;
    const el = els[n - 1];
    try {
      const p = await doc.getPage(n);
      if (gen !== generation || !rendered.has(n)) return;
      held.set(n, p);
      const s = scale();
      const dpr = window.devicePixelRatio || 1;
      const css = p.getViewport({ scale: s });
      const canvas = document.createElement("canvas");
      canvas.width = Math.floor(css.width * dpr);
      canvas.height = Math.floor(css.height * dpr);
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      canvas.style.display = "block";
      const task = p.render({ canvas, viewport: p.getViewport({ scale: s * dpr }) });
      tasks.set(n, task);
      try {
        await task.promise;
      } finally {
        if (tasks.get(n) === task) tasks.delete(n);
      }
      if (gen !== generation || !rendered.has(n)) return;
      el.replaceChildren(canvas);
      drawBoxes();
      await addTextLayer(n, p, el, s, gen);
      if (gen === generation) drawBoxes();
    } catch {
      // A cancelled render rejects; a page that fails to draw stays blank and is tried again on the next pass.
      if (gen === generation) rendered.delete(n);
    }
  }

  /** Puts the selectable text over the canvas. If it fails the page keeps its canvas, just without selection. */
  async function addTextLayer(n: number, p: PDFPageProxy, el: HTMLDivElement, s: number, gen: number) {
    const css = p.getViewport({ scale: s });
    const layerEl = document.createElement("div");
    layerEl.className = "textLayer";
    el.style.position = "relative";
    el.style.setProperty("--scale-factor", String(s));
    el.style.setProperty("--total-scale-factor", String(s));
    let layer: TextLayer | undefined;
    try {
      el.appendChild(layerEl);
      layer = new TextLayer({ textContentSource: p.streamTextContent(), container: layerEl, viewport: css });
      texts.set(n, layer);
      await layer.render();
    } catch {
      if (!layer || (gen === generation && texts.get(n) === layer)) {
        if (layer) texts.delete(n);
        layerEl.remove();
      }
      return;
    }
    if (gen !== generation || texts.get(n) !== layer) return;
    // As pdf.js's TextLayerBuilder: an end-of-content block that, while a selection is being made, covers the
    // empty space so a drag released there does not select to the page's start or end.
    const end = document.createElement("div");
    end.className = "endOfContent";
    layerEl.append(end);
    layerEl.addEventListener("mousedown", () => layerEl.classList.add("selecting"));
    ends.set(layerEl, end);
  }

  /** Frees a page far from the view: its canvas, any running render and the page data. */
  function release(n: number) {
    rendered.delete(n);
    tasks.get(n)?.cancel();
    tasks.delete(n);
    texts.get(n)?.cancel();
    texts.delete(n);
    const layerEl = els[n - 1]?.querySelector<HTMLDivElement>(".textLayer");
    if (layerEl) ends.delete(layerEl);
    held.get(n)?.cleanup();
    held.delete(n);
    els[n - 1]?.replaceChildren();
    drawBoxes();
  }

  function renderVisible() {
    const top = container.scrollTop - MARGIN_PX;
    const bottom = container.scrollTop + container.clientHeight + MARGIN_PX;
    const farTop = container.scrollTop - MARGIN_PX - EVICT_VIEWPORTS * container.clientHeight;
    const farBottom = container.scrollTop + container.clientHeight + MARGIN_PX + EVICT_VIEWPORTS * container.clientHeight;
    els.forEach((el, i) => {
      const n = i + 1;
      if (el.offsetTop + el.offsetHeight >= top && el.offsetTop <= bottom) void renderPage(n);
      else if (rendered.has(n) && (el.offsetTop + el.offsetHeight < farTop || el.offsetTop > farBottom)) release(n);
    });
  }

  function scrollToPage(n: number) {
    const el = els[n - 1];
    if (!el) return;
    container.scrollTop = Math.max(0, el.offsetTop - GAP_PX);
    programmaticTop = container.scrollTop;
  }

  /** The page at the top edge of the view, and the share of it (gap included) above that edge. */
  function anchor() {
    let at = 1;
    els.forEach((el, i) => {
      if (el.offsetTop - GAP_PX <= container.scrollTop + 0.5) at = i + 1;
    });
    const el = els[at - 1];
    const fraction = el ? (container.scrollTop - (el.offsetTop - GAP_PX)) / (el.offsetHeight + GAP_PX) : 0;
    return { page: at, fraction: Math.min(1, Math.max(0, fraction)) };
  }

  /** Scrolls so the point `anchor()` returned is at the top again, after the pages changed size. */
  function restore(a: { page: number; fraction: number }) {
    const el = els[a.page - 1];
    if (!el) return;
    container.scrollTop = Math.max(0, el.offsetTop - GAP_PX + a.fraction * (el.offsetHeight + GAP_PX));
    programmaticTop = container.scrollTop;
  }

  container.addEventListener("scroll", () => {
    renderVisible();
    if (!els.length || Math.abs(container.scrollTop - programmaticTop) < 2) return;
    programmaticTop = -1;
    // The page at the top edge of the view.
    let at = 1;
    els.forEach((el, i) => {
      if (el.offsetTop - GAP_PX <= container.scrollTop + GAP_PX) at = i + 1;
    });
    if (at !== page) {
      page = at;
      notify();
    }
  });

  // A fit zoom follows the pane's size.
  const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
    if (typeof zoom === "number" || !els.length) return;
    const a = anchor();
    clearRendered();
    layout();
    restore(a);
    renderVisible();
    notify();
  });
  ro?.observe(container);

  // Ported from pdf.js's TextLayerBuilder (pdfjs-dist 6.5.438, web/pdf_viewer.mjs, Apache-2.0): a text layer
  // holding part of the selection is marked "selecting", which spreads its end-of-content block over it; older
  // Chromium also needs that block moved next to the selection's moving end.
  const listening = new AbortController();
  const { signal } = listening;
  const reset = (end: HTMLDivElement, layerEl: HTMLDivElement) => {
    layerEl.append(end);
    end.style.width = "";
    end.style.height = "";
    layerEl.classList.remove("selecting");
  };
  let pointerDown = false;
  document.addEventListener("pointerdown", () => {
    pointerDown = true;
  }, { signal });
  document.addEventListener("pointerup", () => {
    pointerDown = false;
    ends.forEach(reset);
  }, { signal });
  window.addEventListener("blur", () => {
    pointerDown = false;
    ends.forEach(reset);
  }, { signal });
  document.addEventListener("keyup", () => {
    if (!pointerDown) ends.forEach(reset);
  }, { signal });
  let firefoxOrModernChromium: boolean | undefined;
  let prevRange: Range | undefined;
  document.addEventListener("selectionchange", () => {
    const selection = document.getSelection();
    if (!selection || selection.rangeCount === 0) {
      ends.forEach(reset);
      return;
    }
    const active = new Set<HTMLDivElement>();
    for (let i = 0; i < selection.rangeCount; i++) {
      const range = selection.getRangeAt(i);
      if (range.collapsed && !pointerDown) continue;
      for (const layerEl of ends.keys()) {
        if (!active.has(layerEl) && range.intersectsNode(layerEl)) active.add(layerEl);
      }
    }
    for (const [layerEl, end] of ends) {
      if (active.has(layerEl)) layerEl.classList.add("selecting");
      else reset(end, layerEl);
    }
    if (!ends.size) return;
    if (firefoxOrModernChromium === undefined) {
      firefoxOrModernChromium =
        getComputedStyle(ends.keys().next().value!).getPropertyValue("-moz-user-select") === "none";
      if (!firefoxOrModernChromium) {
        const agent = navigator as Navigator & { userAgentData?: { brands: { brand: string; version: string }[] } };
        const chromium = agent.userAgentData
          ? agent.userAgentData.brands.find(({ brand }) => brand === "Chromium")?.version
          : /\bChrome\/(\d+)\b/.exec(navigator.userAgent)?.[1];
        firefoxOrModernChromium = !!chromium && parseInt(chromium, 10) >= 148;
      }
    }
    if (firefoxOrModernChromium) return;
    const range = selection.getRangeAt(0);
    const modifyStart = !!prevRange && (range.compareBoundaryPoints(Range.END_TO_END, prevRange) === 0 ||
      range.compareBoundaryPoints(Range.START_TO_END, prevRange) === 0);
    let anchor: Node = modifyStart ? range.startContainer : range.endContainer;
    if (anchor.nodeType === Node.TEXT_NODE) anchor = anchor.parentNode!;
    if (!modifyStart && range.endOffset === 0) {
      do {
        while (!anchor.previousSibling) anchor = anchor.parentNode!;
        anchor = anchor.previousSibling;
      } while (!anchor.childNodes.length);
    }
    const layerEl = anchor.parentElement?.closest<HTMLDivElement>(".textLayer");
    const end = layerEl ? ends.get(layerEl) : undefined;
    if (layerEl && end) {
      end.style.width = layerEl.style.width;
      end.style.height = layerEl.style.height;
      end.style.userSelect = "text";
      anchor.parentElement!.insertBefore(end, modifyStart ? anchor : anchor.nextSibling);
    }
    prevRange = range.cloneRange();
  }, { signal });

  return {
    get page() {
      return page;
    },
    get pages() {
      return pages;
    },
    get zoom() {
      return zoom;
    },
    get percent() {
      return percent();
    },
    async load(url) {
      const mine = ++loads;
      const task = getDocument({ url });
      let next: PDFDocumentProxy;
      let first: PDFPageProxy;
      try {
        next = await task.promise;
        first = await next.getPage(1);
      } catch (e) {
        void task.destroy();
        throw e;
      }
      if (mine !== loads) {
        void task.destroy();
        return;
      }
      clearRendered();
      clearBoxes();
      void docTask?.destroy();
      docTask = task;
      doc = next;
      pages = next.numPages;
      page = Math.min(Math.max(page, 1), Math.max(pages, 1));
      const v = first.getViewport({ scale: 1 });
      size = { w: v.width, h: v.height };
      els = Array.from({ length: pages }, (_, i) => {
        const el = document.createElement("div");
        el.dataset.page = String(i + 1);
        el.style.margin = `${GAP_PX}px auto`;
        el.style.background = "white"; // the sheet stays white in dark mode
        return el;
      });
      container.replaceChildren(...els);
      layout();
      scrollToPage(page);
      renderVisible();
      notify();
    },
    setPage(n) {
      if (!pages) return;
      page = Math.min(Math.max(Math.round(n), 1), pages);
      scrollToPage(page);
      renderVisible();
      notify();
    },
    setZoom(z) {
      zoom = typeof z === "number" ? Math.min(400, Math.max(25, Math.round(z))) : z;
      if (els.length) {
        const a = anchor();
        clearRendered();
        layout();
        restore(a);
        renderVisible();
      }
      notify();
    },
    pointAt(clientX, clientY) {
      const s = scale();
      for (let i = 0; i < els.length; i++) {
        const r = els[i].getBoundingClientRect();
        if (clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom) {
          return { page: i + 1, x: (clientX - r.left) / s, y: (clientY - r.top) / s };
        }
      }
      return null;
    },
    showBoxes(n, boxes) {
      const el = els[n - 1];
      if (!el || !boxes.length) return;
      clearBoxes();
      shown = { page: n, boxes, at: Date.now() };
      drawBoxes();
      const mid = (boxes[0].y + boxes[0].h / 2) * scale();
      container.scrollTop = Math.max(0, el.offsetTop + mid - container.clientHeight / 2);
      programmaticTop = container.scrollTop;
      renderVisible();
      let at = 1; // the page at the top edge, as the scroll handler finds it (it skips programmatic scrolls)
      els.forEach((e, i) => {
        if (e.offsetTop - GAP_PX <= container.scrollTop + GAP_PX) at = i + 1;
      });
      if (at !== page) {
        page = at;
        notify();
      }
      shownTimer = setTimeout(clearBoxes, BOX_MS);
    },
    subscribe(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    destroy() {
      loads++;
      ro?.disconnect();
      listening.abort();
      clearBoxes();
      clearRendered();
      void docTask?.destroy();
      docTask = null;
      doc = null;
      listeners.clear();
    },
  };
}
