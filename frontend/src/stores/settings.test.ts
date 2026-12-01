import { afterEach, expect, test, vi } from "vitest";
import { useSettings } from "./settings";

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute("style");
});

test("settings: load maps keys to appearance and applies it", async () => {
  const body = {
    "editor.theme": { value: "dark", source: "global" },
    "ui.font": { value: "Inter", source: "default" },
    "ui.scale": { value: 110, source: "global" },
    "editor.font": { value: "JetBrains Mono", source: "default" },
    "editor.font_size": { value: 15, source: "global" },
  };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 200 })));
  await useSettings.getState().load();
  expect(document.documentElement.classList.contains("dark")).toBe(true);
  expect(document.documentElement.style.getPropertyValue("--code-size")).toBe("15px");
  expect(useSettings.getState().values["ui.scale"].value).toBe(110);
});

test("settings: an open project's own editor values win over the global ones; leaving it brings the global back", async () => {
  const global = {
    "editor.theme": { value: "light", source: "default" },
    "ui.font": { value: "IBM Plex Sans", source: "default" },
    "ui.scale": { value: 100, source: "default" },
    "editor.font": { value: "IBM Plex Mono", source: "default" },
    "editor.font_size": { value: 13, source: "default" },
  };
  const forProject = { ...global, "editor.font_size": { value: 18, source: "project" } };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("/projects/p1/") ? forProject : global), { status: 200 })),
  );
  await useSettings.getState().load();
  expect(document.documentElement.style.getPropertyValue("--code-size")).toBe("13px");
  await useSettings.getState().loadProject("p1");
  expect(document.documentElement.style.getPropertyValue("--code-size")).toBe("18px");
  expect(useSettings.getState().values["editor.font_size"].value).toBe(13);
  useSettings.getState().leaveProject("p1");
  expect(document.documentElement.style.getPropertyValue("--code-size")).toBe("13px");
});
