import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useSession } from "./session";
import { mockApi } from "../test/mockApi";
import type { WindowState } from "../api/types";

const layout = { tree_px: 200, tree_visible: true, pdf_px: 0, bottom_px: 104, bottom_visible: true, bottom_user_set: false };
const win = (project_id: string, tree_px = 200): WindowState => ({
  project_id,
  tabs: [],
  active_tab: null,
  layout: { ...layout, tree_px },
});

beforeEach(() => {
  vi.useFakeTimers();
  useSession.setState({ windows: [], loaded: false });
  sessionStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("session: load returns the stored session and keeps its windows", async () => {
  mockApi({ "GET /session": { session: { windows: [win("p1", 260)] } } });
  const s = await useSession.getState().load();
  expect(s?.windows[0].layout?.tree_px).toBe(260);
  expect(useSession.getState().windows).toHaveLength(1);
});

test("session: load answers null when there is no session", async () => {
  mockApi({ "GET /session": { session: null } });
  expect(await useSession.getState().load()).toBeNull();
  expect(useSession.getState().loaded).toBe(true);
});

test("session: writes at most once per 2 s and on pagehide", async () => {
  const api = mockApi({ "GET /session": { session: { windows: [win("other")] } }, "PUT /session": undefined });
  await useSession.getState().load();
  const puts = () => api.calls.filter((c) => c.key === "PUT /session");

  useSession.getState().setWindow(win("p1", 210));
  useSession.getState().setWindow(win("p1", 220));
  await vi.advanceTimersByTimeAsync(0);
  expect(puts()).toHaveLength(1);
  expect(puts()[0].body).toEqual({ windows: [win("other"), win("p1", 220)] });

  useSession.getState().setWindow(win("p1", 230));
  useSession.getState().setWindow(win("p1", 240));
  await vi.advanceTimersByTimeAsync(1900);
  expect(puts()).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(200);
  expect(puts()).toHaveLength(2);
  expect((puts()[1].body as { windows: WindowState[] }).windows[1].layout?.tree_px).toBe(240);

  // Nothing pending: no further writes.
  await vi.advanceTimersByTimeAsync(10000);
  expect(puts()).toHaveLength(2);

  // pagehide writes at once, with keepalive.
  useSession.getState().setWindow(win("p1", 250));
  window.dispatchEvent(new Event("pagehide"));
  expect(puts()).toHaveLength(3);
  const init = api.fn.mock.calls.at(-1)![1] as RequestInit;
  expect(init.keepalive).toBe(true);
});

test("session: switching projects replaces this window's entry", async () => {
  mockApi({ "GET /session": { session: { windows: [win("other")] } }, "PUT /session": undefined });
  await useSession.getState().load();
  useSession.getState().setWindow(win("p1"));
  useSession.getState().setWindow(win("p2"));
  useSession.getState().setWindow(win("p3", 230));
  expect(useSession.getState().windows).toEqual([win("other"), win("p3", 230)]);
});

test("session: a failed write warns once", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  mockApi({ "GET /session": { session: null } }); // PUT answers 404
  vi.resetModules(); // a fresh store, so the once-only flag starts clear
  const { useSession: fresh } = await import("./session");
  await fresh.getState().load();
  fresh.getState().setWindow(win("p1", 210));
  await vi.advanceTimersByTimeAsync(0);
  fresh.getState().setWindow(win("p1", 220));
  await vi.advanceTimersByTimeAsync(2100);
  expect(warn).toHaveBeenCalledTimes(1);
  warn.mockRestore();
});

test("session: switching to a project that already has an entry keeps one entry for it", async () => {
  mockApi({ "GET /session": { session: { windows: [win("a"), win("b", 300)] } }, "PUT /session": undefined });
  await useSession.getState().load();
  useSession.getState().setWindow(win("a", 210)); // this window is on a
  useSession.getState().setWindow(win("b", 220)); // and moves to b, which another window has
  expect(useSession.getState().windows).toEqual([win("b", 220)]);
});

/** A window of its own: a fresh session store with its own sessionStorage, against one shared backend session. */
async function openWindow(storage: Storage) {
  vi.stubGlobal("sessionStorage", storage);
  vi.resetModules();
  const { useSession: store } = await import("./session");
  return {
    run<T>(fn: (s: typeof store) => T): T {
      vi.stubGlobal("sessionStorage", storage);
      return fn(store);
    },
  };
}

function memoryStorage(init: Record<string, string> = {}): Storage {
  const m = new Map(Object.entries(init));
  return {
    get length() {
      return m.size;
    },
    clear: () => m.clear(),
    getItem: (k) => m.get(k) ?? null,
    key: (i) => [...m.keys()][i] ?? null,
    removeItem: (k) => void m.delete(k),
    setItem: (k, v) => void m.set(k, String(v)),
  };
}

function sharedBackend() {
  let stored: WindowState[] = [];
  const api = mockApi({
    "GET /session": () => ({ session: { windows: stored } }),
    "PUT /session": (body: unknown) => {
      stored = (body as { windows: WindowState[] }).windows;
    },
  });
  return { api, stored: () => stored };
}

test("session: two windows writing alternately keep both entries", async () => {
  const backend = sharedBackend();
  const a = await openWindow(memoryStorage());
  const b = await openWindow(memoryStorage());
  await a.run((s) => s.getState().load());
  await b.run((s) => s.getState().load());

  a.run((s) => s.getState().setWindow(win("a", 210)));
  await vi.advanceTimersByTimeAsync(0);
  b.run((s) => s.getState().setWindow(win("b", 220)));
  await vi.advanceTimersByTimeAsync(0);
  expect(backend.stored()).toEqual([win("a", 210), win("b", 220)]);

  await vi.advanceTimersByTimeAsync(2100);
  a.run((s) => s.getState().setWindow(win("a", 230)));
  await vi.advanceTimersByTimeAsync(0);
  b.run((s) => s.getState().setWindow(win("b", 240)));
  await vi.advanceTimersByTimeAsync(0);
  expect(backend.stored()).toEqual([win("a", 230), win("b", 240)]);

  // A project switch in one window replaces only that window's entry.
  await vi.advanceTimersByTimeAsync(2100);
  a.run((s) => s.getState().setWindow(win("c", 250)));
  await vi.advanceTimersByTimeAsync(0);
  expect(backend.stored()).toEqual([win("c", 250), win("b", 240)]);
});

test("session: a window opened with ?project= doesn't replace its opener's entry", async () => {
  const backend = sharedBackend();
  const opener = await openWindow(memoryStorage());
  opener.run((s) => s.getState().setWindow(win("p1")));
  await vi.advanceTimersByTimeAsync(0);
  expect(backend.stored()).toEqual([win("p1")]);

  // window.open copies the opener's sessionStorage, so the new window starts with the opener's project id.
  window.history.replaceState(null, "", "/?project=p2");
  try {
    const child = await openWindow(memoryStorage({ "studio.windowProject": "p1" }));
    child.run((s) => s.getState().setWindow(win("p2", 300)));
    await vi.advanceTimersByTimeAsync(0);
    expect(backend.stored()).toEqual([win("p1"), win("p2", 300)]);
  } finally {
    window.history.replaceState(null, "", "/");
  }
});

test("session: the pagehide write merges this window's entry into the most recent read", async () => {
  const api = mockApi({ "GET /session": { session: { windows: [win("other")] } }, "PUT /session": undefined });
  const w = await openWindow(memoryStorage());
  w.run((s) => s.getState().setWindow(win("p1", 210)));
  await vi.advanceTimersByTimeAsync(0);
  w.run((s) => s.getState().setWindow(win("p1", 220)));
  window.dispatchEvent(new Event("pagehide"));
  const init = api.fn.mock.calls.at(-1)![1] as RequestInit;
  expect(init.keepalive).toBe(true);
  expect(JSON.parse(init.body as string)).toEqual({ windows: [win("other"), win("p1", 220)] });
});
