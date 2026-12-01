import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useConnection } from "./stores/connection";
import { UpdateBanner } from "./screens/BannerSlot";
import { resetUpdateWatch, startUpdateWatch, useUpdate, HIDDEN_RELOAD_MS } from "./update";

const flushDrafts = vi.hoisted(() => vi.fn());
vi.mock("./stores/editor", () => ({ flushDrafts }));

let build: string | null = "aaa";
const status = () => new Response(JSON.stringify({ previous_exit: "clean", notices: [], data_dir: "x", ui_build: build }));

let stop = () => {};
beforeEach(() => {
  build = "aaa";
  flushDrafts.mockReset().mockResolvedValue(true);
  vi.stubGlobal("fetch", vi.fn(async () => status()));
  useConnection.getState().reportSuccess();
  resetUpdateWatch();
});
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const start = async () => {
  stop = startUpdateWatch();
  await act(async () => {});
};
const reconnect = async () => {
  act(() => useConnection.setState({ state: "reconnecting" }));
  act(() => useConnection.setState({ state: "connected" }));
  await act(async () => {});
};

test("update: the same build after a reconnect shows nothing", async () => {
  await start();
  await reconnect();
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(useUpdate.getState().updated).toBe(false);
  expect(flushDrafts).not.toHaveBeenCalled();
});

test("update: a different build after a reconnect flushes the drafts and shows the banner with Reload", async () => {
  await start();
  build = "bbb";
  await reconnect();
  expect(useUpdate.getState().updated).toBe(true);
  expect(flushDrafts).toHaveBeenCalledTimes(1);
  render(<UpdateBanner fallback={null} />);
  expect(screen.getByText("MyLaTeX was updated. Reload to use the new version.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
});

test("update: no build now (null) is not an update", async () => {
  await start();
  build = null;
  await reconnect();
  expect(useUpdate.getState().updated).toBe(false);
});

test("update: a failed status request is not an update", async () => {
  await start();
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
  await reconnect();
  expect(useUpdate.getState().updated).toBe(false);
});

test("update: focus back after more than 60 s hidden checks; a short absence does not", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  await start();
  const setHidden = (hidden: boolean) => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    document.dispatchEvent(new Event("visibilitychange"));
  };
  setHidden(true);
  vi.setSystemTime(Date.now() + HIDDEN_RELOAD_MS - 1000);
  setHidden(false);
  await act(async () => {});
  expect(fetch).toHaveBeenCalledTimes(1);
  build = "bbb";
  setHidden(true);
  vi.setSystemTime(Date.now() + HIDDEN_RELOAD_MS + 1000);
  setHidden(false);
  await act(async () => {});
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(useUpdate.getState().updated).toBe(true);
});

test("update: Reload waits for the drafts, and reloads only after they are stored", async () => {
  const reload = vi.fn();
  vi.stubGlobal("location", { ...window.location, reload });
  await start();
  build = "bbb";
  await reconnect();
  flushDrafts.mockClear();
  let stored!: (ok: boolean) => void;
  flushDrafts.mockReturnValue(new Promise<boolean>((r) => (stored = r)));
  render(<UpdateBanner fallback={null} />);
  await userEvent.click(screen.getByRole("button", { name: "Reload" }));
  expect(flushDrafts).toHaveBeenCalledTimes(1);
  expect(reload).not.toHaveBeenCalled();
  await act(async () => stored(true));
  expect(reload).toHaveBeenCalledTimes(1);
});

test("update: a draft that cannot be stored blocks Reload and says so", async () => {
  const reload = vi.fn();
  vi.stubGlobal("location", { ...window.location, reload });
  await start();
  build = "bbb";
  await reconnect();
  flushDrafts.mockResolvedValue(false);
  render(<UpdateBanner fallback={null} />);
  await userEvent.click(screen.getByRole("button", { name: "Reload" }));
  expect(reload).not.toHaveBeenCalled();
  expect(screen.getByText("Your latest edits aren't stored as a draft yet. Try Reload again.")).toBeInTheDocument();
  flushDrafts.mockResolvedValue(true);
  await userEvent.click(screen.getByRole("button", { name: "Reload" }));
  expect(reload).toHaveBeenCalledTimes(1);
});

test("update: the stop function removes the listeners", async () => {
  await start();
  stop();
  stop = () => {};
  build = "bbb";
  await reconnect();
  Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
  document.dispatchEvent(new Event("visibilitychange"));
  await act(async () => {});
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(useUpdate.getState().updated).toBe(false);
});
