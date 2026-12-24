import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AppNotice } from "../api/types";
import { useRestore } from "../restore";
import { useAppNotices } from "../stores/appNotices";
import { useConnection } from "../stores/connection";
import { useEditor } from "../stores/editor";
import { useProjects } from "../stores/projects";
import { readyTex } from "../test/fixtures";
import { mockApi } from "../test/mockApi";
import { BannerSlot } from "./BannerSlot";
import { useNotices } from "./Notices";

const restored: AppNotice = { code: "database_restored", message: "backend wording", detail: null };
const reset: AppNotice = { code: "database_reset", message: "backend wording", detail: null };
const oldFolder: AppNotice = { code: "old_data_folder", message: "backend wording", detail: { path: "C:\\app\\data" } };

beforeEach(() => {
  useConnection.getState().reportSuccess();
  useRestore.setState({ ready: null, notice: null });
  useAppNotices.setState({ notices: [], dismissed: [] });
  useProjects.setState({ tex: readyTex, texChecking: false });
});
afterEach(() => {
  act(() => useEditor.setState({ drafts: { diskFull: false, lastStoredAt: null } }));
  useRestore.setState({ notice: null });
  vi.unstubAllGlobals();
});

test("banners: package list missing offers Refresh", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "POST /tex/packages/refresh-database": undefined, "GET /tex/status?refresh=true": readyTex });
  useProjects.setState({ tex: { ...readyTex, package_db_ok: false } });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(/MiKTeX's package list is missing/);
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  expect(api.keys()).toEqual(["POST /tex/packages/refresh-database", "GET /tex/status?refresh=true"]);
  await act(async () => {});
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

test("banners: package list refresh failing says so and keeps the banner", async () => {
  const user = userEvent.setup();
  mockApi({
    "POST /tex/packages/refresh-database": () => new Response(JSON.stringify({ code: "tool_failed", message: "initexmf failed" }), { status: 500 }),
  });
  useProjects.setState({ tex: { ...readyTex, package_db_ok: false } });
  render(<BannerSlot />);
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  expect(await screen.findByText(/initexmf failed/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
});

test("banners: database_restored and database_reset copy, dismissible", async () => {
  const user = userEvent.setup();
  useAppNotices.setState({ notices: [restored] });
  const { unmount } = render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "The project list was restored from a backup. Recent changes to it may be missing; your files are untouched.",
  );
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  unmount();

  useAppNotices.setState({ notices: [reset], dismissed: [] });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "The project list was damaged and no backup could be used, so it started empty. Use Open folder to add your projects again; your files are untouched.",
  );
});

test("banners: old data folder offers Show folder, which asks the backend to open it", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "POST /app/open-old-data-dir": undefined });
  useAppNotices.setState({ notices: [oldFolder] });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent("An old data folder was found in the app's code folder.");
  expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show folder" }));
  expect(api.calls).toEqual([{ key: "POST /app/open-old-data-dir", body: undefined }]);
});

const oldOutput: AppNotice = { code: "old_output_folder", message: "backend wording", detail: { path: "C:\\app\\Compiled PDFs" } };

test("banners: earlier PDFs: info, Show folder opens the noticed folder, Dismiss stores the dismissal", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "POST /app/open-old-output-dir": undefined, "POST /app/dismiss-old-output-folder": undefined });
  useAppNotices.setState({ notices: [oldOutput] });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "PDFs from earlier versions are still in C:\\app\\Compiled PDFs. New builds are kept inside the app; use Save PDF to put a copy where you want.",
  );
  await user.click(screen.getByRole("button", { name: "Show folder" }));
  expect(api.calls).toEqual([{ key: "POST /app/open-old-output-dir", body: undefined }]);
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(api.keys()).toContain("POST /app/dismiss-old-output-folder");
});

test("banners: earlier PDFs come after the other start-up notices", () => {
  useAppNotices.setState({ notices: [oldOutput, oldFolder] });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(/old data folder/);
});

const cutShort = (...moves: { project: string; items: [string, string][]; aside: string[] }[]): AppNotice => ({
  code: "unfinished_move", message: "backend wording", detail: { moves },
});

test("banners: a move cut short names the project and its files, and Dismiss stores the dismissal", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "POST /app/dismiss-unfinished-move": undefined });
  useAppNotices.setState({
    notices: [oldFolder, cutShort({ project: "Thesis", items: [["a.png", "figures/a.png"]], aside: ["figures/.a.png.x"] })],
  });
  render(<BannerSlot />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "MyLaTeX stopped while moving files in Thesis, so the move may be half done. Check a.png → figures/a.png. " +
      "Replaced files may still be set aside as figures/.a.png.x.",
  );
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.getByRole("status")).toHaveTextContent(/old data folder/);
  expect(api.keys()).toEqual(["POST /app/dismiss-unfinished-move"]);

  // The backend crashes in another move while this window stays open: it is named too.
  act(() => useAppNotices.setState({ notices: [cutShort({ project: "Notes", items: [["n", "x/n"]], aside: [] })] }));
  expect(screen.getByRole("status")).toHaveTextContent("moving files in Notes");
});

test("banners: a long list of moved files is cut, and every move cut short is named", () => {
  const items = ["a", "b", "c", "d", "e"].map((n): [string, string] => [n, `x/${n}`]);
  useAppNotices.setState({
    notices: [cutShort({ project: "Thesis", items, aside: [] }, { project: "Notes", items: [["n", "x/n"]], aside: [] })],
  });
  render(<BannerSlot />);
  const banner = screen.getByRole("status");
  expect(banner).toHaveTextContent("Check a → x/a, b → x/b, c → x/c and 2 more.");
  expect(banner).toHaveTextContent("moving files in Notes, so the move may be half done. Check n → x/n.");
  expect(banner).not.toHaveTextContent("Replaced files");
});

test("banners: only the highest-priority banner shows", () => {
  useAppNotices.setState({ notices: [oldFolder, restored] });
  useRestore.setState({ notice: 2 });
  useProjects.setState({ tex: { ...readyTex, package_db_ok: false } });
  render(<BannerSlot />);
  const text = () => screen.getByRole("status").textContent;
  expect(screen.getAllByRole("status")).toHaveLength(1);
  expect(text()).toMatch(/package list is missing/);

  // The package list outranks disk full, which outranks the crash notice.
  act(() => useEditor.setState({ drafts: { diskFull: true, lastStoredAt: null } }));
  expect(text()).toMatch(/package list is missing/);
  act(() => useProjects.setState({ tex: readyTex }));
  expect(screen.getByRole("alert")).toHaveTextContent(/disk is full/);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  act(() => useEditor.setState({ drafts: { diskFull: false, lastStoredAt: null } }));

  expect(text()).toMatch(/didn't close properly/);
  act(() => useRestore.setState({ notice: null }));
  expect(text()).toMatch(/restored from a backup/);
  act(() => useAppNotices.setState({ dismissed: ["database_restored"] }));
  expect(text()).toMatch(/old data folder/);
});

test("banners: Show folder for an old data folder that has gone says so", async () => {
  const user = userEvent.setup();
  mockApi({
    "POST /app/open-old-data-dir": () =>
      new Response(JSON.stringify({ code: "not_found", message: "The old data folder no longer exists." }), { status: 404 }),
  });
  useNotices.setState({ items: [] });
  useAppNotices.setState({ notices: [oldFolder] });
  render(<BannerSlot />);
  await user.click(screen.getByRole("button", { name: "Show folder" }));
  await vi.waitFor(() => expect(useNotices.getState().items.map((i) => i.text)).toEqual(["The old data folder no longer exists."]));
});
