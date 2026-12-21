import { ChevronDown, ChevronUp, Crosshair, ExternalLink, LoaderCircle, Maximize, MoveHorizontal, Save, Search, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useReducer, useRef, useState, type KeyboardEvent } from "react";
import { api } from "../../api/client";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { requestShowCursor, useShowInPdf } from "../../pdf/showInPdf";
import { toPdf, toSource } from "../../pdf/synctex";
import { createViewer, type Viewer, type Zoom } from "../../pdf/viewer";
import { currentResolve, goToProblem, nextProblem } from "../../problems";
import { useBuild } from "../../stores/build";
import { effectiveValues, useSettings } from "../../stores/settings";
import { notify } from "../Notices";
import { SHORTCUTS } from "./keys";
import styles from "./PdfPane.module.css";
import { PdfSearch } from "./PdfSearch";

const STEPS = [25, 50, 75, 100, 125, 150, 200, 300, 400];
const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const buildIdOf = (url: string | null) => /\/builds\/([^/]+)\/pdf/.exec(url ?? "")?.[1] ?? null;
/** A Ctrl+click that moved more than this many px since the mouse went down was a drag, not a jump. */
const CLICK_SLOP_PX = 4;
const messageOf = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");

function parseZoom(v: unknown): Zoom {
  return v === "fit-page" || v === "fit-width" ? v : typeof v === "number" ? v : "fit-width";
}

/** The first error F8 would reach, in the project's files. */
const firstError = () => {
  const p = nextProblem(useBuild.getState().problems, null, 1, currentResolve());
  return p?.severity === "error" ? p : null;
};

interface PdfPaneProps {
  /** The selected main file, for the empty state's wording. */
  rootName: string | null;
  /** The selected profile's name when its main file has more than one profile, else null. */
  profileName?: string | null;
}

export function PdfPane({ rootName, profileName = null }: PdfPaneProps) {
  const state = useBuild((s) => s.state);
  const projectBuilt = useBuild((s) => s.projectBuilt);
  const url = useBuild((s) => s.lastGoodPdfUrl);
  const lastGoodAt = useBuild((s) => s.lastGoodAt);
  const finished = useBuild((s) => s.finished);
  const problems = useBuild((s) => s.problems);
  const defaultZoom = useSettings((s) => effectiveValues(s)["preview.default_zoom"]?.value);
  const box = useRef<HTMLDivElement>(null);
  const viewer = useRef<Viewer | null>(null);
  const touchedZoom = useRef(false);
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [draft, setDraft] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  /** Goes up each time a PDF is shown, so an open search runs again on it. */
  const [loads, setLoads] = useState(0);
  const searchField = useRef<HTMLInputElement>(null);
  const v = viewer.current;
  const urlRef = useRef(url);
  urlRef.current = url;

  useEffect(() => {
    const el = box.current as HTMLDivElement;
    const made = createViewer(el, parseZoom(defaultZoom));
    viewer.current = made;
    const stop = made.subscribe(redraw);
    // Ctrl + wheel over the PDF zooms it (the keys Ctrl+= and Ctrl+- belong to the interface size).
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      step(made, e.deltaY < 0 ? 1 : -1);
      touchedZoom.current = true;
    };
    el.addEventListener("wheel", wheel, { passive: false });
    // Ctrl+click on a page opens the source line it comes from. Only a Ctrl+mousedown is stopped, so text selection still works.
    let down: { x: number; y: number } | null = null;
    const mousedown = (e: MouseEvent) => {
      down = e.ctrlKey ? { x: e.clientX, y: e.clientY } : null;
      if (e.ctrlKey) e.preventDefault();
    };
    const click = (e: MouseEvent) => {
      const from = down;
      down = null;
      if (!e.ctrlKey || !from || Math.hypot(e.clientX - from.x, e.clientY - from.y) > CLICK_SLOP_PX) return;
      const id = buildIdOf(urlRef.current);
      const at = made.pointAt(e.clientX, e.clientY);
      if (id && at) toSource(id, at.page, at.x, at.y).catch((err) => setNotice(messageOf(err)));
    };
    el.addEventListener("mousedown", mousedown);
    el.addEventListener("click", click);
    return () => {
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("mousedown", mousedown);
      el.removeEventListener("click", click);
      stop();
      made.destroy();
      viewer.current = null;
    };
    // The viewer is made once; the default zoom is applied by the effect below.
  }, []);

  // The editor's Ctrl+Alt+J: with no PDF shown it does nothing (no notice).
  useEffect(
    () =>
      useShowInPdf.subscribe((s, prev) => {
        if (s.request && s.request !== prev.request) showCursorInPdf(s.request.path, s.request.line);
      }),
    [],
  );

  // The setting may arrive after the pane opens; once the user has picked a zoom it no longer applies.
  useEffect(() => {
    if (!touchedZoom.current) viewer.current?.setZoom(parseZoom(defaultZoom));
  }, [defaultZoom]);

  useEffect(() => {
    const made = viewer.current;
    if (!made || !url) return;
    let live = true;
    made
      .load(url)
      .then(() => {
        if (!live) return;
        setNotice(null);
        setLoads((n) => n + 1);
        useBuild.getState().setPages(made.pages);
      })
      .catch((e) => live && setNotice(`The PDF could not be shown. ${messageOf(e)}`));
    return () => {
      live = false;
    };
  }, [url]);

  // A new build's `finished` replaces the one the page count was stored on.
  const finishedAt = finished?.at;
  useEffect(() => {
    if (state === "built" && viewer.current?.pages) useBuild.getState().setPages(viewer.current.pages);
  }, [state, finishedAt]);

  function step(target: Viewer, dir: 1 | -1) {
    const now = target.percent;
    const next = dir > 0 ? STEPS.find((s) => s > now) : [...STEPS].reverse().find((s) => s < now);
    if (next !== undefined) target.setZoom(next);
  }
  const zoomTo = (z: Zoom) => {
    touchedZoom.current = true;
    viewer.current?.setZoom(z);
  };

  function commitPage() {
    const n = Number(draft);
    if (draft !== null && draft.trim() !== "" && Number.isFinite(n)) viewer.current?.setPage(n);
    setDraft(null);
  }

  // The backend shows Windows' Save as, or writes to the chosen folder (spec 5.3); the window closing closes the dialog.
  const [saving, setSaving] = useState(false);
  const saveOpen = useRef(false);
  useEffect(
    () => () => {
      if (saveOpen.current) api.post("/dialog/folder/cancel").catch(() => {});
    },
    [],
  );

  async function savePdf() {
    const id = buildIdOf(url);
    if (!id || saveOpen.current) return;
    saveOpen.current = true;
    setSaving(true);
    try {
      const r = await api.post<{ saved?: string; cancelled?: boolean }>(`/builds/${id}/save-pdf`);
      if (r.saved) {
        const at = r.saved.lastIndexOf("\\");
        const dir = r.saved.slice(0, at);
        notify({ text: `Saved ${r.saved.slice(at + 1)} to ${dir.endsWith(":") ? `${dir}\\` : dir}.` });
      }
    } catch (e) {
      setNotice(messageOf(e));
    } finally {
      saveOpen.current = false;
      setSaving(false);
    }
  }

  async function openInReader() {
    const id = buildIdOf(url);
    if (!id) return;
    try {
      await api.post(`/builds/${id}/open-pdf`);
    } catch (e) {
      setNotice(messageOf(e));
    }
  }

  function showCursorInPdf(path: string, line: number) {
    const id = buildIdOf(urlRef.current);
    const made = viewer.current;
    if (id && made) toPdf(id, path, line, made).catch((e) => setNotice(messageOf(e)));
  }

  /** Opens the search field, or focuses it (its text selected) when it is open. */
  function openSearch() {
    if (!searching) setSearching(true); // the field focuses itself when it opens
    searchField.current?.focus();
    searchField.current?.select();
  }
  function closeSearch() {
    setSearching(false);
    box.current?.focus();
  }
  // Ctrl+F searches the PDF only while focus is in this pane; in the editor it stays the editor's own search.
  function onPaneKey(e: KeyboardEvent) {
    if (!hasPdf || !e.ctrlKey || e.altKey || e.shiftKey || e.key.toLowerCase() !== "f") return;
    e.preventDefault();
    openSearch();
  }

  const goToError = () => {
    const p = firstError();
    if (p) goToProblem(p);
  };
  const hasError = state === "failed" && firstError() !== null;
  const GoToError = (
    <Button size="sm" onClick={goToError} disabled={!hasError}>
      Go to error (F8)
    </Button>
  );

  const hasPdf = url !== null;
  const SaveButton = (
    <Button
      className={styles.wide}
      aria-label="Save PDF"
      title={hasPdf ? "Save PDF" : "Nothing to save yet. Compile first."}
      disabled={!hasPdf || saving}
      onClick={() => void savePdf()}
    >
      <Save size={16} aria-hidden="true" />
      <span data-label>Save PDF</span>
    </Button>
  );
  const zoom = v?.zoom ?? "fit-width";
  const options = [...STEPS, ...(typeof zoom === "number" && !STEPS.includes(zoom) ? [zoom] : [])].sort((a, b) => a - b);
  const pages = v?.pages ?? 0;
  const page = v?.page ?? 1;
  const failedAt = finished ? clock(finished.at) : "";

  return (
    <div className={styles.pane} onKeyDown={onPaneKey}>
      {hasPdf && (
        <div role="toolbar" aria-label="PDF controls" className={styles.toolbar}>
          <Button variant="ghost" className={styles.icon} aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => v?.setPage(page - 1)}>
            <ChevronUp size={16} aria-hidden="true" />
          </Button>
          <span className={styles.pageField}>
            <input
              type="text"
              inputMode="numeric"
              autoComplete="off"
              name="pdf-page"
              aria-label="Page"
              className={styles.input}
              value={draft ?? String(page)}
              onChange={(e) => setDraft(e.target.value)}
              onFocus={(e) => e.target.select()}
              onBlur={commitPage}
              onKeyDown={(e) => {
                if (e.key === "Enter") commitPage();
                else if (e.key === "Escape") setDraft(null);
              }}
            />
            <span>/ {pages}</span>
          </span>
          <Button variant="ghost" className={styles.icon} aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => v?.setPage(page + 1)}>
            <ChevronDown size={16} aria-hidden="true" />
          </Button>
          <span className={styles.divider} aria-hidden="true" />
          <Button variant="ghost" className={styles.icon} aria-label="Zoom out" title="Zoom out (or Ctrl + scroll over the PDF)" onClick={() => v && (touchedZoom.current = true, step(v, -1))}>
            <ZoomOut size={16} aria-hidden="true" />
          </Button>
          <select
            aria-label="Zoom"
            name="pdf-zoom"
            className={styles.select}
            value={String(zoom)}
            onChange={(e) => zoomTo(e.target.value === "fit-width" || e.target.value === "fit-page" ? e.target.value : Number(e.target.value))}
          >
            <option value="fit-width">Fit width</option>
            <option value="fit-page">Fit page</option>
            {options.map((p) => (
              <option key={p} value={p}>
                {p}%
              </option>
            ))}
          </select>
          <Button variant="ghost" className={styles.icon} aria-label="Zoom in" title="Zoom in (or Ctrl + scroll over the PDF)" onClick={() => v && (touchedZoom.current = true, step(v, 1))}>
            <ZoomIn size={16} aria-hidden="true" />
          </Button>
          <Button variant="ghost" className={styles.icon} aria-label="Fit width" title="Fit width" aria-pressed={zoom === "fit-width"} onClick={() => zoomTo("fit-width")}>
            <MoveHorizontal size={16} aria-hidden="true" />
          </Button>
          <Button variant="ghost" className={styles.icon} aria-label="Fit page" title="Fit page" aria-pressed={zoom === "fit-page"} onClick={() => zoomTo("fit-page")}>
            <Maximize size={16} aria-hidden="true" />
          </Button>
          <Button className={styles.wide} aria-label="Show in PDF" title={`Show the cursor's line in the PDF (${SHORTCUTS.showInPdf}). Ctrl+click the PDF to go to the source.`} onClick={requestShowCursor}>
            <Crosshair size={16} aria-hidden="true" />
            <span data-label>Show in PDF</span>
          </Button>
          <Button className={styles.wide} aria-label="Search the PDF" title="Search the PDF (Ctrl+F)" aria-expanded={searching} onClick={openSearch}>
            <Search size={16} aria-hidden="true" />
            <span data-label>Search</span>
          </Button>
          {searching && v && <PdfSearch viewer={v} loads={loads} onClose={closeSearch} inputRef={searchField} />}
          <span className={styles.spacer} />
          {SaveButton}
          <Button className={styles.wide} aria-label="Open in reader" title="Open in reader" onClick={() => void openInReader()}>
            <ExternalLink size={16} aria-hidden="true" />
            <span data-label>Open in reader</span>
          </Button>
        </div>
      )}
      {!hasPdf && (
        <div role="toolbar" aria-label="PDF controls" className={styles.toolbar}>
          <span className={styles.spacer} />
          {SaveButton}
        </div>
      )}
      {notice && (
        <Banner kind="warning" onDismiss={() => setNotice(null)}>
          {notice}
        </Banner>
      )}
      {hasPdf && state === "failed" && (
        <Banner kind="warning" action={hasError ? { label: "Go to error (F8)", onClick: goToError } : undefined}>
          <strong>Last build failed</strong> at {failedAt}. Showing the last good build, from {lastGoodAt ? clock(lastGoodAt) : "earlier"}.
        </Banner>
      )}
      <div ref={box} className={styles.scroll} hidden={!hasPdf} tabIndex={0} role="region" aria-label="PDF pages" />
      {!hasPdf && state === "failed" && (
        <div role="status" className={styles.empty}>
          <p>
            <strong>Last build failed</strong> at {failedAt}
            {finished ? ` · ${finished.errors} ${finished.errors === 1 ? "error" : "errors"}` : ""}. There is no earlier PDF to show.
          </p>
          {problems.find((p) => p.severity === "error") && <p className={styles.firstError}>{problems.find((p) => p.severity === "error")?.message}</p>}
          {GoToError}
        </div>
      )}
      {!hasPdf && state === "building" && (
        <p className={styles.empty}>
          <LoaderCircle size={16} aria-hidden="true" className={styles.spin} /> Building the PDF…
        </p>
      )}
      {!hasPdf && (state === "never" || state === "built") && (
        <p className={styles.empty}>
          {projectBuilt && rootName
            ? // Spec 3.1: after a switch, the selected main file and profile have no PDF of their own.
              `Compile ${rootName}${profileName ? ` (${profileName})` : ""} to see it.`
            : `No PDF yet. Press ${SHORTCUTS.compile} to compile ${rootName ?? "the main file"}.`}
        </p>
      )}
    </div>
  );
}
