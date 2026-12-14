import { getDocument, GlobalWorkerOptions, TextLayer, type PDFDocumentLoadingTask, type PDFDocumentProxy, type PDFPageProxy, type RenderTask } from "pdfjs-dist";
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
  /** Pages whose data is held (for cleanup when they are released). */
  let held = new Map<number, PDFPageProxy>();
  let generation = 0; // bumped when what is on screen is no longer valid
  let loads = 0;
  let programmaticTop = -1;
  const listeners = new Set<() => void>();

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

  function clearRendered() {
    generation++;
    tasks.forEach((t) => t.cancel());
    tasks = new Map();
    texts.forEach((t) => t.cancel());
    texts = new Map();
    held.forEach((p) => p.cleanup());
    held = new Map();
    rendered = new Set();
    els.forEach((el) => el.replaceChildren());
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
      await addTextLayer(n, p, el, s, gen);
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
    layerEl.style.width = `${css.width}px`;
    layerEl.style.height = `${css.height}px`;
    el.style.position = "relative";
    el.style.setProperty("--scale-factor", String(s));
    el.style.setProperty("--total-scale-factor", String(s));
    el.appendChild(layerEl);
    const layer = new TextLayer({ textContentSource: p.streamTextContent(), container: layerEl, viewport: css });
    texts.set(n, layer);
    try {
      await layer.render();
    } catch {
      if (gen === generation && texts.get(n) === layer) {
        texts.delete(n);
        layerEl.remove();
      }
    }
  }

  /** Frees a page far from the view: its canvas, any running render and the page data. */
  function release(n: number) {
    rendered.delete(n);
    tasks.get(n)?.cancel();
    tasks.delete(n);
    texts.get(n)?.cancel();
    texts.delete(n);
    held.get(n)?.cleanup();
    held.delete(n);
    els[n - 1]?.replaceChildren();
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
    subscribe(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    destroy() {
      loads++;
      ro?.disconnect();
      clearRendered();
      void docTask?.destroy();
      docTask = null;
      doc = null;
      listeners.clear();
    },
  };
}
