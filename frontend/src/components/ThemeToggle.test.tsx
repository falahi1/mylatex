import { afterEach, expect, test, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { SettingValue } from "../api/types";
import { useSettings } from "../stores/settings";
import { mockApi } from "../test/mockApi";
import { ThemeToggle } from "./ThemeToggle";

afterEach(() => vi.unstubAllGlobals());

/** A matchMedia whose preference can change; returns the function that changes it. */
function systemPrefers(dark: boolean) {
  const listeners = new Set<() => void>();
  let matches = dark;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return matches;
    },
    addEventListener: (_: string, l: () => void) => listeners.add(l),
    removeEventListener: (_: string, l: () => void) => listeners.delete(l),
  }));
  return (next: boolean) => {
    matches = next;
    listeners.forEach((l) => l());
  };
}

const settings = (theme: string): Record<string, SettingValue> => ({
  "editor.theme": { value: theme, source: "global" },
  "ui.font": { value: "IBM Plex Sans", source: "default" },
  "ui.scale": { value: 100, source: "default" },
  "editor.font": { value: "IBM Plex Mono", source: "default" },
  "editor.font_size": { value: 13, source: "default" },
});

test("theme toggle: switches to the opposite of the shown theme, including from system", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "PATCH /settings": (b: unknown) => settings((b as Record<string, string>)["editor.theme"]) });
  systemPrefers(true);

  useSettings.setState({ values: settings("system") });
  const { unmount } = render(<ThemeToggle />);
  await user.click(screen.getByRole("button", { name: "Switch to light theme" }));
  expect(api.calls[0]).toEqual({ key: "PATCH /settings", body: { "editor.theme": "light" } });
  expect(await screen.findByRole("button", { name: "Switch to dark theme" })).toBeInTheDocument();
  unmount();

  systemPrefers(false);
  useSettings.setState({ values: settings("system") });
  render(<ThemeToggle />);
  await user.click(screen.getByRole("button", { name: "Switch to dark theme" }));
  expect(api.calls[1].body).toEqual({ "editor.theme": "dark" });
  expect(await screen.findByRole("button", { name: "Switch to light theme" })).toBeInTheDocument();
});

test("theme toggle: follows a Windows theme change while on system", async () => {
  const user = userEvent.setup();
  const api = mockApi({ "PATCH /settings": (b: unknown) => settings((b as Record<string, string>)["editor.theme"]) });
  const change = systemPrefers(false);
  useSettings.setState({ values: settings("system") });
  render(<ThemeToggle />);
  expect(screen.getByRole("button", { name: "Switch to dark theme" })).toBeInTheDocument();

  act(() => change(true));
  expect(screen.queryByRole("button", { name: "Switch to dark theme" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Switch to light theme" }));
  expect(api.calls[0].body).toEqual({ "editor.theme": "light" });
  expect(await screen.findByRole("button", { name: "Switch to dark theme" })).toBeInTheDocument();
});

test("theme toggle: explicit dark shows the sun", () => {
  systemPrefers(false);
  useSettings.setState({ values: settings("dark") });
  render(<ThemeToggle />);
  expect(screen.getByRole("button", { name: "Switch to light theme" })).toBeInTheDocument();
});
