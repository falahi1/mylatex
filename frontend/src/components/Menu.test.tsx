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

test("menu: stays inside the window when its trigger is near the left edge", async () => {
  const user = userEvent.setup();
  const width = 220;
  const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.getAttribute("role") === "menu") {
      const left = this.style.left ? parseFloat(this.style.left) : window.innerWidth - parseFloat(this.style.right) - width;
      return DOMRect.fromRect({ x: left, y: 0, width, height: 100 });
    }
    return DOMRect.fromRect({ x: 140, y: 90, width: 20, height: 20 }); // trigger: right edge at 160px
  });
  render(<Menu label="Actions" items={[{ label: "One", onSelect: () => {} }]} />);
  await user.click(screen.getByRole("button", { name: "Actions" }));
  expect(screen.getByRole("menu").getBoundingClientRect().left).toBeGreaterThanOrEqual(0);
  rect.mockRestore();
});

test("menu: opens above its trigger when it would pass the bottom edge", async () => {
  const user = userEvent.setup();
  const height = 100;
  const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.getAttribute("role") === "menu") {
      return DOMRect.fromRect({ x: 0, y: parseFloat(this.style.top), width: 220, height });
    }
    return DOMRect.fromRect({ x: 300, y: window.innerHeight - 30, width: 20, height: 20 }); // trigger near the bottom
  });
  render(<Menu label="Actions" items={[{ label: "One", onSelect: () => {} }]} />);
  await user.click(screen.getByRole("button", { name: "Actions" }));
  const menu = screen.getByRole("menu").getBoundingClientRect();
  expect(menu.bottom).toBeLessThanOrEqual(window.innerHeight - 30); // above the trigger
  expect(menu.top).toBeGreaterThanOrEqual(0);
  rect.mockRestore();
});

test("menu: a disabled trigger can't open the menu", async () => {
  const user = userEvent.setup();
  render(<Menu label="Actions" disabled triggerTitle="Paused" items={[{ label: "One", onSelect: () => {} }]} />);
  const trigger = screen.getByRole("button", { name: "Actions" });
  expect(trigger).toBeDisabled();
  expect(trigger).toHaveAttribute("title", "Paused");
  await user.click(trigger);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
});

test("menu: the open menu is limited to the window's height and scrolls", async () => {
  const user = userEvent.setup();
  // jsdom has no scrollIntoView.
  const scroll = vi.fn();
  HTMLElement.prototype.scrollIntoView = scroll;
  render(<Menu label="Actions" items={[{ label: "One", onSelect: () => {} }, { label: "Two", onSelect: () => {} }]} />);
  await user.click(screen.getByRole("button", { name: "Actions" }));
  const menu = screen.getByRole("menu");
  expect(menu.style.maxHeight).toBe(`${window.innerHeight - 8}px`);
  expect(getComputedStyle(menu).overflowY).toBe("auto");
  await user.keyboard("{ArrowDown}");
  const two = screen.getByRole("menuitem", { name: "Two" });
  expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
  expect(scroll.mock.contexts).toContain(two);
  Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
});

test("menu: a disabled item can be reached but not chosen", async () => {
  const user = userEvent.setup();
  const one = vi.fn();
  render(<Menu label="Actions" items={[{ label: "One", disabled: true, onSelect: one }, { label: "Two", onSelect: () => {} }]} />);
  await user.click(screen.getByRole("button", { name: "Actions" }));
  const item = screen.getByRole("menuitem", { name: "One" });
  expect(item).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByRole("menuitem", { name: "Two" })).not.toHaveAttribute("aria-disabled");
  expect(item).toHaveFocus();
  await user.keyboard("{Enter}");
  await user.click(item);
  expect(one).not.toHaveBeenCalled();
  expect(screen.getByRole("menu")).toBeInTheDocument();
});
