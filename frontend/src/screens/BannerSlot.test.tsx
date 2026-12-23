import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useRestore } from "../restore";
import { useConnection } from "../stores/connection";
import { useUpdate } from "../update";
import { useEditor } from "../stores/editor";
import { newTabId } from "../stores/editorShared";
import { useProjects } from "../stores/projects";
import { renderEditor } from "../test/editor";
import { readyTex } from "../test/fixtures";
import { mockApi } from "../test/mockApi";
import { BannerSlot } from "./BannerSlot";
import { ProjectList } from "./projects/ProjectList";

const after = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
const crash = /didn't close properly/;

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useRestore.setState({ ready: null, notice: null });
});
afterEach(() => {
  act(() => useConnection.getState().reportSuccess());
  useRestore.setState({ notice: null });
  vi.unstubAllGlobals();
});

test("banners: in the editor they sit under the top bar, one at a time in priority order", async () => {
  renderEditor();
  const topBar = (await screen.findByRole("region", { name: "Editor" })).ownerDocument.querySelector("header")!;
  act(() => useRestore.setState({ notice: 2 }));
  const notice = screen.getByText(crash).closest("[role=status]")!;
  expect(after(topBar, notice)).toBe(true);

  // The down bar outranks the crash notice: only one shows.
  act(() => useConnection.setState({ state: "down" }));
  const down = screen.getByText(/Lost contact with the app/).closest("[role=alert]")!;
  expect(after(topBar, down)).toBe(true);
  expect(screen.queryByText(crash)).not.toBeInTheDocument();

  // The disk-full banner outranks the crash notice too.
  act(() => useConnection.setState({ state: "connected" }));
  act(() => useEditor.setState({ drafts: { diskFull: true, lastStoredAt: null } }));
  expect(screen.getByText(/the disk is full/)).toBeInTheDocument();
  expect(screen.queryByText(crash)).not.toBeInTheDocument();
  act(() => useEditor.setState({ drafts: { diskFull: false, lastStoredAt: null } }));
  expect(screen.getByText(crash)).toBeInTheDocument();
});

test("banners: on the project list they sit under the header", async () => {
  mockApi({ "GET /projects": [], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [], loaded: false, tex: null, current: null });
  render(<ProjectList onNewProject={() => {}} onOpenFolder={() => {}} onImportZip={() => {}} />);
  act(() => useConnection.setState({ state: "down" }));
  const header = document.querySelector("header")!;
  const down = (await screen.findByText(/Lost contact with the app/)).closest("[role=alert]")!;
  expect(after(header, down)).toBe(true);
});

test("down bar: after 30 s it offers Copy unsaved text, which copies every unsaved tab, closed ones too", async () => {
  vi.useFakeTimers();
  try {
    const writeText = vi.fn(async (_text: string) => {});
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const tab = (path: string, text: string, unsaved: boolean) => ({
      id: newTabId(), path, text, unsaved, baseHash: "h", encoding: "utf-8", eol: "lf" as const, diskChanged: false,
      state: "normal" as const, cursor: { line: 1, column: 1 }, scrollTop: 0,
    });
    useEditor.getState().leave();
    useEditor.getState().enter("p1");
    useEditor.setState({ tabs: [tab("a.tex", "A", true), tab("b.tex", "B", false), tab("sub/c.tex", "C", true)], active: "a.tex" });
    useEditor.getState().close("sub/c.tex"); // closed with unsaved edits: its kept copy counts

    render(<BannerSlot />);
    act(() => useConnection.setState({ state: "down" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Lost contact with the app. Your edits are still in this window, so don't close it. Saving and compiling are paused. Start MyLaTeX again by running `mylatex` in your project folder; this window reconnects by itself.",
    );
    expect(screen.queryByRole("button", { name: "Copy unsaved text" })).not.toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(29_999));
    expect(screen.queryByRole("button", { name: "Copy unsaved text" })).not.toBeInTheDocument();
    await act(async () => vi.advanceTimersByTime(1));

    fireEvent.click(screen.getByRole("button", { name: "Copy unsaved text" }));
    await act(async () => {});
    expect(writeText).toHaveBeenCalledWith("=== a.tex ===\nA\n=== sub/c.tex ===\nC\n");
    expect(screen.getByRole("alert")).toHaveTextContent("Copied 2 files");
  } finally {
    vi.useRealTimers();
    useEditor.getState().leave();
  }
});

test("update banner: sits after the down bar and before the TeX and other banners", async () => {
  mockApi({ "GET /projects": [], "GET /drafts": [], "GET /tex/status": readyTex });
  useProjects.setState({ projects: [], loaded: false, tex: null, current: null });
  render(<ProjectList onNewProject={() => {}} onOpenFolder={() => {}} onImportZip={() => {}} />);
  act(() => useRestore.setState({ notice: 2 }));
  expect(await screen.findByText(crash)).toBeInTheDocument();
  act(() => useProjects.setState({ tex: { ...readyTex, ready: false, tools: { ...readyTex.tools, perl: { path: null, version: null } } } }));
  expect(screen.getByText(/Can't compile: Perl not found/)).toBeInTheDocument();
  act(() => useUpdate.setState({ updated: true }));
  expect(screen.getByText(/MyLaTeX was updated/)).toBeInTheDocument();
  expect(screen.queryByText(/Can't compile/)).not.toBeInTheDocument();
  expect(screen.queryByText(crash)).not.toBeInTheDocument();
  act(() => useConnection.setState({ state: "down" }));
  expect(screen.getByText(/Lost contact with the app/)).toBeInTheDocument();
  expect(screen.queryByText(/MyLaTeX was updated/)).not.toBeInTheDocument();
  act(() => useUpdate.setState({ updated: false }));
  act(() => useProjects.setState({ tex: null }));
});
