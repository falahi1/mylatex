import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { events } from "../api/events";
import { useProjects } from "../stores/projects";
import { project } from "../test/fixtures";
import { mockApi } from "../test/mockApi";
import { NOTICE_MS, Notices, notify, useNotices } from "./Notices";

class MockSocket {
  static instances: MockSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  close() {}
}

let seq = 0;
const finished = (project_id: string, status: string, over: Record<string, unknown> = {}) =>
  MockSocket.instances.at(-1)!.onmessage!({
    data: JSON.stringify({
      type: "build.finished", ts: "2026-11-08T14:09:00+00:00", seq: ++seq, build_id: "b1", project_id, status,
      failure_code: null, error_count: 0, warning_count: 0, pdf_url: null, duration_ms: 2800, ...over,
    }),
  });

const cv = project({ id: "p1", name: "CV" });
const lab = project({ id: "p2", name: "Lab_Notes_2025", path: "C:\\Users\\a\\LaTeX\\lab" });

beforeEach(() => {
  vi.stubGlobal("WebSocket", MockSocket);
  events.connect();
  useNotices.setState({ items: [] });
  useProjects.setState({ projects: [cv, lab], current: "p1" });
});
afterEach(() => {
  events.disconnect();
  MockSocket.instances = [];
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("notices: a build finishing in another project shows a notice with Switch to it; none for this window's project", async () => {
  const api = mockApi({
    "GET /projects/p2": lab,
    "POST /projects/open": lab,
    "POST /projects/p2/drafts/check": [],
    "GET /session": { session: null },
  });
  render(<Notices />);
  const region = screen.getByRole("status");
  expect(region).toHaveAttribute("aria-live", "polite");

  act(() => finished("p1", "succeeded"));
  expect(region).toBeEmptyDOMElement();

  act(() => finished("p2", "succeeded"));
  expect(region).toHaveTextContent("Lab_Notes_2025 built in 2.8 s");
  act(() => finished("p2", "failed", { error_count: 1 }));
  expect(region).toHaveTextContent("Lab_Notes_2025 failed to build: 1 error");
  act(() => finished("p2", "cancelled"));
  expect(screen.getAllByRole("listitem")).toHaveLength(2);

  fireEvent.click(screen.getAllByRole("button", { name: "Switch to it" })[0]);
  await act(async () => {});
  expect(api.keys()).toContain("POST /projects/open");
  expect(useProjects.getState().current).toBe("p2");
});

test("notices: notify() takes any text and an optional action", () => {
  const onClick = vi.fn();
  render(<Notices />);
  act(() => notify({ text: "3 added, 1 replaced, 0 skipped", action: { label: "Undo", onClick } }));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(onClick).toHaveBeenCalled();
  expect(screen.queryByText("3 added, 1 replaced, 0 skipped")).not.toBeInTheDocument();
});

test("notices: a notice without a button still fades after 6 s, not while hovered", () => {
  vi.useFakeTimers();
  render(<Notices />);
  act(() => notify({ text: "Plain" }));
  act(() => notify({ text: "Hovered" }));
  const hovered = screen.getByText("Hovered").closest("li")!;
  fireEvent.mouseEnter(hovered);

  act(() => void vi.advanceTimersByTime(5_999));
  expect(screen.getByText("Plain")).toBeInTheDocument();
  act(() => void vi.advanceTimersByTime(1));
  expect(screen.queryByText("Plain")).not.toBeInTheDocument();

  // Held while hovered, however long.
  act(() => void vi.advanceTimersByTime(60_000));
  expect(screen.getByText("Hovered")).toBeInTheDocument();

  // Released: a full 6 s again.
  fireEvent.mouseLeave(hovered);
  act(() => void vi.advanceTimersByTime(5_999));
  expect(screen.getByText("Hovered")).toBeInTheDocument();
  act(() => void vi.advanceTimersByTime(1));
  expect(screen.queryByText("Hovered")).not.toBeInTheDocument();
});

test("notices: a persistent notice does not fade and closes with Close", () => {
  vi.useFakeTimers();
  render(<Notices />);
  act(() => notify({ text: "2 added, 1 failed", details: ["big.pdf: too large."], persistent: true }));
  act(() => void vi.advanceTimersByTime(60_000));
  expect(screen.getByText("2 added, 1 failed")).toBeInTheDocument();
  expect(screen.getByText("big.pdf: too large.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("2 added, 1 failed")).not.toBeInTheDocument();
});

test("notices: two identical detail lines both show, without a duplicate-key warning", () => {
  const error = vi.spyOn(console, "error").mockImplementation(() => {});
  render(<Notices />);
  act(() => notify({ text: "0 added, 2 failed", details: ["fig.png: locked.", "fig.png: locked."], persistent: true }));
  expect(screen.getAllByText("fig.png: locked.")).toHaveLength(2);
  expect(error.mock.calls.flat().join(" ")).not.toMatch(/same key/);
  error.mockRestore();
});

test("notices: a notice with a button stays until closed", () => {
  vi.useFakeTimers();
  render(<Notices />);
  act(() => notify({ text: "Lab built", action: { label: "Switch to it", onClick: () => {} } }));
  act(() => void vi.advanceTimersByTime(NOTICE_MS * 2));
  expect(screen.getByText("Lab built")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Switch to it" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("Lab built")).not.toBeInTheDocument();
});
