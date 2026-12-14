import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { ApiError } from "../api/client";
import { DraftsBanner } from "../screens/DraftsBanner";
import { useConnection } from "../stores/connection";
import { useEditor } from "../stores/editor";
import { mockApi } from "../test/mockApi";
import { createDraftSender, RETRY_MS } from "./sender";

beforeEach(() => {
  vi.useFakeTimers();
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  useEditor.getState().leave();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** A put that records each call; `delayMs` keeps a request in flight that long. */
function recorder(delayMs = 0) {
  const sent: { path: string; text: string; at: number; keepalive: boolean }[] = [];
  let inFlight = 0;
  let maxInFlight = 0;
  const put = vi.fn(async (path: string, text: string, keepalive?: boolean) => {
    inFlight++;
    maxInFlight = Math.max(maxInFlight, inFlight);
    sent.push({ path, text, at: Date.now(), keepalive: Boolean(keepalive) });
    try {
      if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
    } finally {
      inFlight--;
    }
  });
  return { put, sent, maxInFlight: () => maxInFlight };
}

test("drafts sender: sends 1 s after typing stops", async () => {
  const r = recorder();
  const s = createDraftSender({ put: r.put });
  s.edited("main.tex", "a");
  await vi.advanceTimersByTimeAsync(500);
  s.edited("main.tex", "ab");
  await vi.advanceTimersByTimeAsync(999);
  expect(r.sent).toEqual([]);
  await vi.advanceTimersByTimeAsync(1);
  expect(r.sent.map((x) => x.text)).toEqual(["ab"]);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(r.sent).toHaveLength(1);
  s.dispose();
});

test("drafts sender: continuous typing sends every 5 s, one in flight", async () => {
  // Requests that take 1.5 s, so a newer edit always arrives while one is in flight.
  const r = recorder(1500);
  const s = createDraftSender({ put: r.put });
  const start = Date.now();
  let text = "";
  for (let i = 0; i < 300; i++) {
    text += "x";
    s.edited("main.tex", text);
    await vi.advanceTimersByTimeAsync(100); // 30 s of typing, no pause
  }
  const during = r.sent.map((x) => x.at - start);
  expect(during[0]).toBeLessThanOrEqual(5000);
  for (let i = 1; i < during.length; i++) expect(during[i] - during[i - 1]).toBeLessThanOrEqual(5100);
  expect(during.length).toBeGreaterThanOrEqual(5);
  expect(r.maxInFlight()).toBe(1);

  // Slower than the 5 s limit: the newer text waits for the request, then goes as soon as it returns.
  const slow = recorder(7000);
  const t = createDraftSender({ put: slow.put });
  t.edited("a.tex", "1");
  await vi.advanceTimersByTimeAsync(1000); // sent at 1 s, back at 8 s
  t.edited("a.tex", "12");
  await vi.advanceTimersByTimeAsync(6900);
  expect(slow.sent.map((x) => x.text)).toEqual(["1"]);
  await vi.advanceTimersByTimeAsync(100);
  expect(slow.sent.map((x) => x.text)).toEqual(["1", "12"]);
  expect(slow.maxInFlight()).toBe(1);

  // When typing stops, the last text is sent.
  await vi.advanceTimersByTimeAsync(3000);
  expect(r.sent.at(-1)?.text).toBe(text);
  s.dispose();
  t.dispose();
});

test("drafts sender: flush on blur, tab switch and pagehide", async () => {
  const r = recorder();
  const s = createDraftSender({ put: r.put });
  s.edited("a.tex", "1");
  window.dispatchEvent(new Event("blur"));
  await vi.advanceTimersByTimeAsync(0);
  expect(r.sent).toEqual([expect.objectContaining({ path: "a.tex", text: "1", keepalive: false })]);

  s.edited("a.tex", "12");
  window.dispatchEvent(new Event("pagehide"));
  await vi.advanceTimersByTimeAsync(0);
  expect(r.sent[1]).toEqual(expect.objectContaining({ text: "12", keepalive: true }));
  s.dispose();
  window.dispatchEvent(new Event("blur"));
  expect(r.sent).toHaveLength(2);

  // Tab switch, through the editor store.
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": { path: "a.tex", content: "A\n", hash: "ha", encoding: "utf-8", eol: "lf", warnings: [] },
    "GET /projects/p1/file?path=b.tex": { path: "b.tex", content: "B\n", hash: "hb", encoding: "utf-8", eol: "lf", warnings: [] },
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  ed.activate("a.tex");
  ed.setText("a.tex", "A changed\n");
  ed.activate("b.tex");
  await vi.advanceTimersByTimeAsync(0);
  expect(api.calls.filter((c) => c.key === "PUT /projects/p1/draft")).toEqual([
    { key: "PUT /projects/p1/draft", body: { path: "a.tex", content: "A changed\n", base_hash: "ha", encoding: "utf-8", eol: "lf" } },
  ]);
});

test("drafts sender: flushes after reconnect", async () => {
  const r = recorder();
  const s = createDraftSender({ put: r.put });

  // Down: nothing is sent, nothing is lost.
  useConnection.setState({ state: "down" });
  s.edited("a.tex", "1");
  await vi.advanceTimersByTimeAsync(10_000);
  expect(r.sent).toEqual([]);
  s.edited("a.tex", "12");
  act(() => useConnection.getState().reportSuccess());
  await vi.advanceTimersByTimeAsync(0);
  expect(r.sent.map((x) => x.text)).toEqual(["12"]);

  // A failed send keeps its text and goes again after reconnect.
  r.put.mockRejectedValueOnce(new ApiError(0, "network", "Could not reach the app"));
  s.edited("a.tex", "123");
  await vi.advanceTimersByTimeAsync(1000);
  expect(r.put).toHaveBeenCalledTimes(2);
  useConnection.setState({ state: "down" });
  await vi.advanceTimersByTimeAsync(10_000);
  expect(r.put).toHaveBeenCalledTimes(2);
  act(() => useConnection.getState().reportSuccess());
  await vi.advanceTimersByTimeAsync(0);
  expect(r.put).toHaveBeenCalledTimes(3);
  expect(r.sent.at(-1)?.text).toBe("123");

  // Leaving the project while down: the sender is disposed, and the text still goes on reconnect.
  useConnection.setState({ state: "down" });
  s.edited("a.tex", "1234");
  s.flush();
  s.dispose();
  act(() => useConnection.getState().reportSuccess());
  await vi.advanceTimersByTimeAsync(0);
  expect(r.sent.at(-1)?.text).toBe("1234");
  expect(r.put).toHaveBeenCalledTimes(4);
});

test("drafts sender: disk_full (507) shows the banner \"Can't store recovery copies: the disk is full…\" with the time of the last stored draft; it clears after the next successful draft", async () => {
  vi.setSystemTime(new Date(2026, 10, 8, 14, 9, 0));
  let full = false;
  mockApi({
    "GET /projects/p1/file?path=main.tex": { path: "main.tex", content: "x\n", hash: "h1", encoding: "utf-8", eol: "lf", warnings: [] },
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": () =>
      full ? new Response(JSON.stringify({ code: "disk_full", message: "Not enough disk space to save" }), { status: 507 }) : undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("main.tex");
  render(createElement(DraftsBanner));

  ed.setText("main.tex", "x1\n");
  await act(() => vi.advanceTimersByTimeAsync(1000)); // stored at 14:09:01
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();

  full = true;
  await act(() => vi.advanceTimersByTimeAsync(5 * 60_000)); // 14:14
  ed.setText("main.tex", "x12\n");
  await act(() => vi.advanceTimersByTimeAsync(1000));
  const banner = screen.getByRole("alert");
  expect(banner).toHaveTextContent(/^Can't store recovery copies: the disk is full\./);
  expect(banner).toHaveTextContent("14:09");

  full = false;
  await act(() => vi.advanceTimersByTimeAsync(1000)); // the failed draft retries on the next tick
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("flushAll: a draft typed just before leaving is sent and awaited", async () => {
  let release!: () => void;
  const put = vi.fn((_path: string, _text: string) => new Promise<void>((r) => (release = r)));
  const sender = createDraftSender({ put });
  sender.edited("a.tex", "first");
  sender.flush(); // in flight now
  sender.edited("a.tex", "typed last");
  let done: boolean | undefined;
  void sender.flushAll().then((ok) => (done = ok));
  await vi.advanceTimersByTimeAsync(0);
  expect(put).toHaveBeenCalledTimes(1);
  expect(done).toBeUndefined();
  release();
  await vi.advanceTimersByTimeAsync(0);
  expect(put).toHaveBeenCalledTimes(2);
  expect(put.mock.calls[1][1]).toBe("typed last");
  expect(done).toBeUndefined();
  release();
  await vi.advanceTimersByTimeAsync(0);
  expect(done).toBe(true);
  sender.dispose();
});

test("flushAll: false when a request fails, and when it takes longer than the timeout", async () => {
  const failing = createDraftSender({ put: async () => Promise.reject(new Error("disk")) });
  failing.edited("a.tex", "x");
  let ok: boolean | undefined;
  void failing.flushAll().then((v) => (ok = v));
  await vi.advanceTimersByTimeAsync(0);
  expect(ok).toBe(false);
  failing.dispose();

  const slow = createDraftSender({ put: () => new Promise<void>(() => {}) });
  slow.edited("b.tex", "y");
  let slowOk: boolean | undefined;
  void slow.flushAll(2000).then((v) => (slowOk = v));
  await vi.advanceTimersByTimeAsync(1999);
  expect(slowOk).toBeUndefined();
  await vi.advanceTimersByTimeAsync(1);
  expect(slowOk).toBe(false);
  slow.dispose();
});

test("flushAll: true when nothing is pending", async () => {
  const sender = createDraftSender({ put: async () => {} });
  expect(await sender.flushAll()).toBe(true);
  sender.dispose();
});

/** A put that always rejects, until `failing` is cleared. */
function flaky() {
  const state = { failing: true };
  const put = vi.fn(async () => {
    if (state.failing) throw new ApiError(0, "network", "Could not reach the app");
  });
  return { put, state };
}

test("draft sender: failed sends back off 1, 2, 4, 8, 16 then 30 s", async () => {
  expect(RETRY_MS).toEqual([1000, 2000, 4000, 8000, 16000, 30000]);
  const f = flaky();
  const s = createDraftSender({ put: f.put });
  s.edited("a.tex", "x");
  await vi.advanceTimersByTimeAsync(1000); // first send, fails
  expect(f.put).toHaveBeenCalledTimes(1);
  let elapsed = 0;
  for (const [at, calls] of [[1000, 2], [3000, 3], [7000, 4], [15000, 5], [31000, 6], [61000, 7]]) {
    await vi.advanceTimersByTimeAsync(at - elapsed);
    elapsed = at;
    expect(f.put).toHaveBeenCalledTimes(calls);
  }
  s.dispose();
});

test("draft sender: a success resets the wait to 1 s", async () => {
  const f = flaky();
  const s = createDraftSender({ put: f.put });
  s.edited("a.tex", "x");
  await vi.advanceTimersByTimeAsync(1000); // fail 1, next wait 1 s
  await vi.advanceTimersByTimeAsync(1000); // fail 2, next wait 2 s
  await vi.advanceTimersByTimeAsync(2000); // fail 3, next wait 4 s
  expect(f.put).toHaveBeenCalledTimes(3);
  f.state.failing = false;
  await vi.advanceTimersByTimeAsync(4000); // succeeds
  expect(f.put).toHaveBeenCalledTimes(4);
  f.state.failing = true;
  s.edited("a.tex", "y");
  await vi.advanceTimersByTimeAsync(1000); // fails once
  expect(f.put).toHaveBeenCalledTimes(5);
  await vi.advanceTimersByTimeAsync(999);
  expect(f.put).toHaveBeenCalledTimes(5);
  await vi.advanceTimersByTimeAsync(1);
  expect(f.put).toHaveBeenCalledTimes(6);
  s.dispose();
});

test("draft sender: a new edit resets the wait", async () => {
  const f = flaky();
  const s = createDraftSender({ put: f.put });
  s.edited("a.tex", "x");
  await vi.advanceTimersByTimeAsync(1000 + 1000 + 2000); // three failures, next wait 4 s
  expect(f.put).toHaveBeenCalledTimes(3);
  s.edited("a.tex", "xy");
  await vi.advanceTimersByTimeAsync(999);
  expect(f.put).toHaveBeenCalledTimes(3);
  await vi.advanceTimersByTimeAsync(1); // normal 1 s idle
  expect(f.put).toHaveBeenCalledTimes(4);
  await vi.advanceTimersByTimeAsync(1000); // and the wait after that failure is 1 s again
  expect(f.put).toHaveBeenCalledTimes(5);
  s.dispose();
});

test("draft sender: reconnecting sends pending text at once and resets the wait", async () => {
  const f = flaky();
  const s = createDraftSender({ put: f.put });
  s.edited("a.tex", "x");
  await vi.advanceTimersByTimeAsync(1000 + 1000 + 2000); // three failures, next wait 4 s
  expect(f.put).toHaveBeenCalledTimes(3);
  useConnection.setState({ state: "down" });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(f.put).toHaveBeenCalledTimes(3);
  act(() => useConnection.getState().reportSuccess());
  await vi.advanceTimersByTimeAsync(0);
  expect(f.put).toHaveBeenCalledTimes(4); // at once, still failing
  await vi.advanceTimersByTimeAsync(999);
  expect(f.put).toHaveBeenCalledTimes(4);
  await vi.advanceTimersByTimeAsync(1);
  expect(f.put).toHaveBeenCalledTimes(5);
  s.dispose();
});
