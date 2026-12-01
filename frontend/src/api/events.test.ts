import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createEvents } from "./events";
import { useConnection } from "../stores/connection";

class MockSocket {
  static instances: MockSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  close() {
    this.closed = true;
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  MockSocket.instances = [];
  vi.stubGlobal("WebSocket", MockSocket);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 200 })));
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("events: dispatches by type and reconnects with back-off", () => {
  const events = createEvents();
  const built = vi.fn();
  const other = vi.fn();
  const off = events.subscribe("build.finished", built);
  events.subscribe("file.changed", other);
  events.connect();
  events.connect(); // one socket only
  expect(MockSocket.instances).toHaveLength(1);
  expect(MockSocket.instances[0].url).toMatch(/^wss?:\/\/.+\/ws\?window=[A-Za-z0-9_-]+$/);

  MockSocket.instances[0].onopen!();
  const msg = { type: "build.finished", seq: 1, ts: "t", build_id: "b1", status: "ok" };
  MockSocket.instances[0].onmessage!({ data: JSON.stringify(msg) });
  MockSocket.instances[0].onmessage!({ data: "not json" });
  expect(built).toHaveBeenCalledWith(msg);
  expect(other).not.toHaveBeenCalled();

  off();
  MockSocket.instances[0].onmessage!({ data: JSON.stringify(msg) });
  expect(built).toHaveBeenCalledTimes(1);

  const delays = [500, 1000, 2000, 4000, 5000, 5000];
  let n = 1;
  for (const d of delays) {
    MockSocket.instances[n - 1].onclose!();
    vi.advanceTimersByTime(d - 1);
    expect(MockSocket.instances).toHaveLength(n);
    vi.advanceTimersByTime(1);
    expect(MockSocket.instances).toHaveLength(++n);
  }

  // an open resets the back-off
  MockSocket.instances[n - 1].onopen!();
  MockSocket.instances[n - 1].onclose!();
  vi.advanceTimersByTime(500);
  expect(MockSocket.instances).toHaveLength(n + 1);
  events.disconnect();
});

test("events: socket close reports reconnecting and open reports connected", () => {
  const events = createEvents();
  events.connect();
  MockSocket.instances[0].onopen!();
  expect(useConnection.getState().state).toBe("connected");
  MockSocket.instances[0].onclose!();
  expect(useConnection.getState().state).toBe("reconnecting");
  vi.advanceTimersByTime(500);
  MockSocket.instances[1].onopen!();
  expect(useConnection.getState().state).toBe("connected");
  events.disconnect();
});

test("events: a throwing handler doesn't stop the others (logged once); non-object messages are ignored", () => {
  const error = vi.spyOn(console, "error").mockImplementation(() => {});
  const events = createEvents();
  const after = vi.fn();
  events.subscribe("file.changed", () => {
    throw new Error("broken handler");
  });
  events.subscribe("file.changed", after);
  events.connect();
  const ws = MockSocket.instances[0];
  ws.onopen!();
  const msg = JSON.stringify({ type: "file.changed", project_id: "p1", path: "a.tex", change: "modified", hash: "h", ts: "t", seq: 1 });
  ws.onmessage!({ data: msg });
  ws.onmessage!({ data: msg });
  expect(after).toHaveBeenCalledTimes(2);
  expect(error).toHaveBeenCalledTimes(1);
  for (const data of ["null", "42", '"text"', "[1]"]) expect(() => ws.onmessage!({ data })).not.toThrow();
  expect(after).toHaveBeenCalledTimes(2);
  events.disconnect();
});
