import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { events } from "../../api/events";
import { startAgentWindow } from "../../agent/requests";
import { useAgent } from "../../agent/store";
import { useConnection } from "../../stores/connection";
import { useEditor } from "../../stores/editor";
import { mockApi } from "../../test/mockApi";
import { fakeEvents } from "../../test/socket";
import { AgentPresence, PRESENCE_MS } from "./AgentPresence";

beforeEach(() => {
  vi.useFakeTimers();
  useConnection.getState().reportSuccess();
  mockApi({});
});
afterEach(() => {
  events.disconnect();
  useEditor.getState().leave();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const change = (over: Record<string, unknown> = {}) => ({
  change_id: "c1", project_id: "p1", path: "chapters/results.tex", label: "Claude", colour: "agent-claude",
  reason: "r", start_line: 41, end_line: 42, ...over,
});

test("presence label appears and fades", async () => {
  const { emit } = fakeEvents();
  useEditor.getState().enter("p1");
  const stop = startAgentWindow("p1");
  render(<AgentPresence />);
  expect(screen.getByRole("status")).toBeEmptyDOMElement();

  act(() => emit("agent.change", change()));
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("Claude is editing results.tex, line 41");
  expect(status.firstElementChild).toHaveStyle({ color: "var(--agent-claude)" });
  expect(PRESENCE_MS).toBe(5000);

  // More activity keeps it; 5 s without any takes it away.
  await act(() => vi.advanceTimersByTimeAsync(4000));
  act(() => emit("agent.change", change({ change_id: "c2", start_line: 7, label: "Codex", colour: "agent-codex" })));
  await act(() => vi.advanceTimersByTimeAsync(4000));
  expect(status).toHaveTextContent("Codex is editing results.tex, line 7");
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(status).toBeEmptyDOMElement();

  // Another project's agent says nothing here.
  act(() => emit("agent.change", change({ project_id: "p2" })));
  expect(status).toBeEmptyDOMElement();
  stop();
  expect(useAgent.getState().presence).toBeNull();
});
