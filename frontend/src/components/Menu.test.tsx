import { expect, test, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Menu } from "./Menu";

test("menu: arrows move, Enter selects, Esc closes and returns focus", async () => {
  const user = userEvent.setup();
  const a = vi.fn();
  const b = vi.fn();
  render(<Menu label="Actions" items={[{ label: "One", onSelect: a }, "separator", { label: "Two", onSelect: b }]} />);
  const trigger = screen.getByRole("button", { name: "Actions" });
  await user.click(trigger);
  expect(screen.getByRole("menu", { name: "Actions" })).toBeInTheDocument();
  expect(screen.getByRole("menuitem", { name: "One" })).toHaveFocus();
  await user.keyboard("{ArrowDown}");
  expect(screen.getByRole("menuitem", { name: "Two" })).toHaveFocus();
  await user.keyboard("{ArrowDown}");
  expect(screen.getByRole("menuitem", { name: "One" })).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();

  await user.click(trigger);
  await user.keyboard("{ArrowDown}{Enter}");
  expect(b).toHaveBeenCalledTimes(1);
  expect(a).not.toHaveBeenCalled();
  expect(trigger).toHaveFocus();
});
