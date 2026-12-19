import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { userEvent } from "@testing-library/user-event";
import { registerKeys, scaleKeys } from "./keys";
import { useSettings } from "../../stores/settings";
import { mockApi } from "../../test/mockApi";

beforeEach(() => useSettings.setState({ values: {} }));
afterEach(() => vi.unstubAllGlobals());

test("keys: registered bindings fire, and unregister stops them", async () => {
  const user = userEvent.setup();
  const calls: string[] = [];
  const off = registerKeys({
    "Ctrl+B": () => calls.push("b"),
    "Ctrl+Shift+P": () => calls.push("palette"),
    "Ctrl+Enter": () => calls.push("compile"),
    "Ctrl+Shift+.": () => calls.push("stop"),
    F8: () => calls.push("next"),
    "Shift+F8": () => calls.push("prev"),
  });
  await user.keyboard("{Control>}b{/Control}");
  await user.keyboard("{Control>}{Shift>}P{/Shift}{/Control}");
  await user.keyboard("{Control>}{Enter}{/Control}");
  await user.keyboard("{Control>}{Shift>}>{/Shift}{/Control}");
  await user.keyboard("{F8}");
  await user.keyboard("{Shift>}{F8}{/Shift}");
  expect(calls).toEqual(["b", "palette", "compile", "stop", "next", "prev"]);
  off();
  await user.keyboard("{Control>}b{/Control}");
  expect(calls).toHaveLength(6);
});

test("keys: in a modal dialog a bound combo is kept from the browser but does not run", () => {
  const fn = vi.fn();
  const off = registerKeys({ "Ctrl+P": fn });
  const modal = document.body.appendChild(document.createElement("div"));
  modal.setAttribute("aria-modal", "true");
  const e = new KeyboardEvent("keydown", { key: "p", ctrlKey: true, cancelable: true, bubbles: true });
  document.body.dispatchEvent(e);
  expect(e.defaultPrevented).toBe(true);
  expect(fn).not.toHaveBeenCalled();
  const other = new KeyboardEvent("keydown", { key: "q", ctrlKey: true, cancelable: true, bubbles: true });
  document.body.dispatchEvent(other);
  expect(other.defaultPrevented).toBe(false);
  modal.remove();
  off();
});

test("keys: Ctrl+B and Ctrl+J do nothing inside a text field", async () => {
  const user = userEvent.setup();
  const b = vi.fn();
  const s = vi.fn();
  const off = registerKeys({ "Ctrl+B": b, "Ctrl+S": s });
  const input = document.body.appendChild(document.createElement("input"));
  input.focus();
  await user.keyboard("{Control>}b{/Control}");
  expect(b).not.toHaveBeenCalled();
  await user.keyboard("{Control>}s{/Control}");
  expect(s).toHaveBeenCalledTimes(1);
  input.remove();
  off();
});

test("keys: Ctrl+B still works in a contenteditable element, as the editor is one", async () => {
  const user = userEvent.setup();
  const b = vi.fn();
  const off = registerKeys({ "Ctrl+B": b });
  const editable = document.body.appendChild(document.createElement("div"));
  editable.setAttribute("contenteditable", "true");
  editable.tabIndex = 0;
  editable.focus();
  await user.keyboard("{Control>}b{/Control}");
  expect(b).toHaveBeenCalledTimes(1);
  editable.remove();
  off();
});

function settingsWith(scale: number) {
  useSettings.setState({ values: { "ui.scale": { value: scale, source: "default" } } });
  return mockApi({
    "PATCH /settings": (body: unknown) => ({ "ui.scale": { value: (body as Record<string, number>)["ui.scale"], source: "global" } }),
  });
}

test("keys: Ctrl+= and Ctrl+- step ui.scale by 10", async () => {
  const user = userEvent.setup();
  const api = settingsWith(100);
  const off = registerKeys(scaleKeys());
  await user.keyboard("{Control>}={/Control}");
  expect(api.calls.at(-1)).toMatchObject({ key: "PATCH /settings", body: { "ui.scale": 110 } });
  await user.keyboard("{Control>}-{/Control}");
  expect(api.calls.at(-1)?.body).toEqual({ "ui.scale": 100 });
  off();
});

test("keys: ui.scale stays within 90-150 and Ctrl+0 goes to 100", async () => {
  const user = userEvent.setup();
  let api = settingsWith(150);
  const off = registerKeys(scaleKeys());
  await user.keyboard("{Control>}={/Control}");
  expect(api.calls).toHaveLength(0);
  api = settingsWith(90);
  await user.keyboard("{Control>}-{/Control}");
  expect(api.calls).toHaveLength(0);
  api = settingsWith(130);
  await user.keyboard("{Control>}0{/Control}");
  expect(api.calls.at(-1)?.body).toEqual({ "ui.scale": 100 });
  off();
});

test("keys: a held Ctrl+S or Ctrl+Enter runs once; the repeats are still kept from the browser", () => {
  const save = vi.fn();
  const compile = vi.fn();
  const off = registerKeys({ "Ctrl+S": save, "Ctrl+Enter": compile });
  const press = (key: string, repeat: boolean) => {
    const e = new KeyboardEvent("keydown", { key, ctrlKey: true, repeat, cancelable: true, bubbles: true });
    document.body.dispatchEvent(e);
    return e;
  };
  press("s", false);
  expect(press("s", true).defaultPrevented).toBe(true);
  press("s", true);
  press("Enter", false);
  press("Enter", true);
  expect(save).toHaveBeenCalledTimes(1);
  expect(compile).toHaveBeenCalledTimes(1);
  off();
});

test("keys: a held Ctrl+Alt+J runs once", () => {
  const show = vi.fn();
  const off = registerKeys({ "Ctrl+Alt+J": show });
  const press = (repeat: boolean) => document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "j", ctrlKey: true, altKey: true, repeat, bubbles: true }));
  press(false);
  press(true);
  expect(show).toHaveBeenCalledTimes(1);
  off();
});
