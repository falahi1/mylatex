import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useProjects } from "../stores/projects";
import { readyTex } from "../test/fixtures";
import { mockApi } from "../test/mockApi";
import { TexBanners } from "./TexBanners";

beforeEach(() => useProjects.setState({ tex: null, texChecking: false }));
afterEach(() => vi.unstubAllGlobals());

test("project list: TeX banner \"Can't compile: Perl not found…\" when a required tool is missing", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "GET /tex/status?refresh=true": readyTex });
  useProjects.setState({ tex: { ...readyTex, ready: false, tools: { ...readyTex.tools, perl: { path: null, version: null } } } });
  render(<TexBanners />);
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Can't compile: Perl not found. latexmk needs it. Install Strawberry Perl, then press Re-check. You can keep editing.",
  );
  await user.click(screen.getByRole("button", { name: "Re-check" }));
  expect(api.keys()).toEqual(["GET /tex/status?refresh=true"]);
  await act(async () => {});
  expect(useProjects.getState().tex?.ready).toBe(true);
});

test("banner: auto-install warning when tex.status auto_install is not \"never\"; How to explains the MiKTeX Console setting; dismissible until restart", async () => {
  const user = userEvent.setup();
  useProjects.setState({ tex: { ...readyTex, auto_install: "always" } });
  const { unmount } = render(<TexBanners />);
  expect(screen.getByRole("status")).toHaveTextContent(/MiKTeX may install packages during a build/);

  await user.click(screen.getByRole("button", { name: "How to" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("MiKTeX Console");
  expect(dialog).toHaveTextContent("Install missing packages on-the-fly");
  await user.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  unmount();

  // Dismissed until the app restarts: another screen (a new mount) doesn't bring it back.
  const again = render(<TexBanners />);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  again.unmount();

  // "never" shows nothing
  useProjects.setState({ tex: readyTex });
  render(<TexBanners />);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
