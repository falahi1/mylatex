import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useConnection } from "./connection";

const ok = () => Promise.resolve(new Response("{}", { status: 200 }));
const bad = () => Promise.reject(new TypeError("Failed to fetch"));

beforeEach(() => {
  vi.useFakeTimers();
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("connection: down after failed pings, recovers on reconnect", async () => {
  const f = vi.fn((..._args: unknown[]) => bad());
  vi.stubGlobal("fetch", f);
  useConnection.getState().reportFailure("socket");
  expect(useConnection.getState().state).toBe("reconnecting");
  await vi.advanceTimersByTimeAsync(0);
  expect(f).toHaveBeenCalledTimes(1);
  expect(f.mock.calls[0][0]).toBe("/api/v1/app/status");
  expect(useConnection.getState().state).toBe("reconnecting");
  await vi.advanceTimersByTimeAsync(999);
  expect(f).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(f).toHaveBeenCalledTimes(2);
  expect(useConnection.getState().state).toBe("down");

  useConnection.getState().reportSuccess();
  expect(useConnection.getState().state).toBe("connected");
});

test("connection: a successful ping keeps the state out of down", async () => {
  vi.stubGlobal("fetch", vi.fn().mockImplementationOnce(bad).mockImplementation(ok));
  useConnection.getState().reportFailure("socket");
  await vi.advanceTimersByTimeAsync(3000);
  expect(useConnection.getState().state).toBe("reconnecting");
});

test("connection: an API failure with the socket open returns to connected when pings succeed", async () => {
  vi.stubGlobal("fetch", vi.fn(ok));
  useConnection.getState().reportFailure();
  await vi.advanceTimersByTimeAsync(0);
  expect(useConnection.getState().state).toBe("connected");
});
