import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { events } from "../api/events";
import { mockApi as mockRoutes } from "../test/mockApi";
import { useConnection } from "./connection";
import { useEditor } from "./editor";

class MockSocket {
  static instances: MockSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  close() {}
}

/** The routes plus an empty drafts list (a failed drafts lookup opens a tab "unchecked"). */
const mockApi = (routes: Record<string, unknown>) => mockRoutes({ "GET /projects/p1/drafts": [], ...routes });

const file = (path: string, content: string, hash: string, eol = "lf") => ({
  path,
  content,
  hash,
  encoding: "utf-8",
  eol,
  warnings: [],
});

beforeEach(() => {
  vi.useFakeTimers();
  useConnection.getState().reportSuccess();
});
afterEach(() => {
  useEditor.getState().leave();
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("editor: saving a file with CRLF keeps eol \"crlf\" in the request", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\n", "h1", "crlf"),
    "PUT /projects/p1/file": { hash: "h2", history_id: "x" },
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("main.tex");
  ed.setText("main.tex", "a\nb\nc\n");
  expect(await ed.save("main.tex")).toBe("saved");
  const put = api.calls.find((c) => c.key === "PUT /projects/p1/file");
  expect(put?.body).toEqual({ path: "main.tex", content: "a\nb\nc\n", base_hash: "h1", encoding: "utf-8", eol: "crlf" });
  const tab = useEditor.getState().tabs[0];
  expect(tab).toMatchObject({ baseHash: "h2", unsaved: false, eol: "crlf", text: "a\nb\nc\n" });
});

test("editor: a disk check whose answer arrives after the tab was saved does not bring back the old text", async () => {
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  let slow = false;
  mockApi({
    "GET /projects/p1/file?path=a.tex": async () => {
      if (slow) await gate; // the read starts before the save and ends after it
      return file("a.tex", "A\n", "ha");
    },
    "PUT /projects/p1/file": { hash: "h2", history_id: null },
    "PUT /projects/p1/draft": undefined,
  });
  MockSocket.instances = [];
  vi.stubGlobal("WebSocket", MockSocket);
  events.connect();
  const socket = MockSocket.instances[0];
  socket.onopen!();
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  slow = true;
  socket.onmessage!({ data: JSON.stringify({ type: "file.changed", ts: "t", seq: 1, project_id: "p1", path: "a.tex", hash: "hx", change: "modified" }) });
  ed.setText("a.tex", "A mine\n");
  expect(await ed.save("a.tex")).toBe("saved");
  release();
  await vi.advanceTimersByTimeAsync(0);
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A mine\n", baseHash: "h2", unsaved: false, state: "normal" });
});

test("editor: file.changed for a clean tab reloads it silently; for an unsaved tab marks it", async () => {
  MockSocket.instances = [];
  vi.stubGlobal("WebSocket", MockSocket);
  let disk = { a: file("a.tex", "A\n", "ha"), b: file("b.tex", "B\n", "hb") };
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": () => disk.a,
    "GET /projects/p1/file?path=b.tex": () => disk.b,
    "PUT /projects/p1/draft": undefined,
    "PUT /projects/p1/file": () => new Response(JSON.stringify({ code: "conflict", message: "File changed on disk" }), { status: 409 }),
  });
  events.connect();
  const socket = MockSocket.instances[0];
  socket.onopen!();
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  ed.setText("b.tex", "B mine\n");

  const changed = (path: string, hash: string) =>
    socket.onmessage!({
      data: JSON.stringify({ type: "file.changed", ts: "t", seq: 1, project_id: "p1", path, hash, change: "modified" }),
    });
  disk = { a: file("a.tex", "A new\n", "ha2"), b: file("b.tex", "B theirs\n", "hb2") };
  changed("a.tex", "ha2");
  changed("b.tex", "hb2");
  await vi.advanceTimersByTimeAsync(0);

  const [a, b] = useEditor.getState().tabs;
  expect(a).toMatchObject({ text: "A new\n", baseHash: "ha2", unsaved: false, diskChanged: false, state: "normal" });
  expect(b).toMatchObject({ text: "B mine\n", baseHash: "hb", unsaved: true, diskChanged: true, state: "normal" });
  // The unsaved tab was not reloaded: only a.tex was read again.
  expect(api.keys().filter((k) => k.startsWith("GET /projects/p1/file")).length).toBe(3);

  // Another project's event, or our own save's hash, changes nothing.
  socket.onmessage!({
    data: JSON.stringify({ type: "file.changed", ts: "t", seq: 2, project_id: "p2", path: "a.tex", hash: "zz", change: "modified" }),
  });
  changed("a.tex", "ha2");
  await vi.advanceTimersByTimeAsync(0);
  expect(api.keys().filter((k) => k.startsWith("GET /projects/p1/file")).length).toBe(3);

  // Ctrl+S on the marked tab meets the conflict; after that, no further PUT for it.
  expect(await useEditor.getState().save("b.tex")).toBe("conflict");
  expect(useEditor.getState().tabs[1].state).toBe("conflict");
  expect(await useEditor.getState().save("b.tex")).toBe("conflict");
  expect(api.keys().filter((k) => k === "PUT /projects/p1/file")).toHaveLength(1);
});

test("editor: save while the app is down sends nothing", async () => {
  const api = mockApi({ "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha") });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "A2\n");
  useConnection.setState({ state: "down" });
  await expect(ed.save("a.tex")).rejects.toThrow();
  expect(api.keys().filter((k) => !k.startsWith("GET"))).toEqual([]);
  expect(useEditor.getState().tabs[0].unsaved).toBe(true);
});

test("editor: saveAll sends every unsaved tab and applies the new hashes", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=b.tex": file("b.tex", "B\n", "hb", "crlf"),
    "GET /projects/p1/file?path=c.tex": file("c.tex", "C\n", "hc"),
    "POST /projects/p1/files/save-all": { saved: [{ path: "a.tex", hash: "ha2", history_id: null }, { path: "b.tex", hash: "hb2", history_id: null }], conflict: null },
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  await ed.open("c.tex");
  ed.setText("a.tex", "A2\n");
  ed.setText("b.tex", "B2\n");
  expect(await ed.saveAll()).toBe("saved");
  expect(api.calls.find((c) => c.key === "POST /projects/p1/files/save-all")?.body).toEqual({
    files: [
      { path: "a.tex", content: "A2\n", base_hash: "ha", encoding: "utf-8", eol: "lf" },
      { path: "b.tex", content: "B2\n", base_hash: "hb", encoding: "utf-8", eol: "crlf" },
    ],
  });
  expect(useEditor.getState().tabs.map((t) => [t.baseHash, t.unsaved])).toEqual([
    ["ha2", false],
    ["hb2", false],
    ["hc", false],
  ]);
  // Nothing unsaved: no request at all.
  const before = api.calls.length;
  expect(await useEditor.getState().saveAll()).toBe("saved");
  expect(api.calls.length).toBe(before);
});

const draft = (path: string, content: string, base_hash: string) => ({
  path,
  content,
  base_hash,
  encoding: "utf-8",
  eol: "lf",
  saved_at: "2026-11-08T14:09:00Z",
});
const slow = <T,>(ms: number, value: T) => () => new Promise<T>((r) => setTimeout(() => r(value), ms));

test("editor: closing an unsaved tab and reopening it restores the edits", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "A mine\n");
  ed.close("a.tex");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A mine\n", baseHash: "ha", unsaved: true, state: "normal" });
  // Typing on goes on from the restored text, so the stored draft keeps everything.
  useEditor.getState().setText("a.tex", "A mine more\n");
  await vi.advanceTimersByTimeAsync(1000);
  expect(api.calls.filter((c) => c.key === "PUT /projects/p1/draft").at(-1)?.body).toMatchObject({ content: "A mine more\n", base_hash: "ha" });
});

test("editor: opening a file with a stored draft restores it unsaved", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/drafts": [draft("b.tex", "other", "hb"), draft("a.tex", "A draft\n", "ha")],
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A draft\n", baseHash: "ha", unsaved: true, state: "normal" });
  await vi.advanceTimersByTimeAsync(10_000);
  expect(api.keys().filter((k) => k.startsWith("PUT"))).toEqual([]);
});

test("editor: a stored draft on a changed file opens as conflict", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A theirs\n", "h-new"),
    "GET /projects/p1/drafts": [draft("a.tex", "A draft\n", "h-old")],
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A draft\n", unsaved: true, state: "conflict" });
  expect(await useEditor.getState().save("a.tex")).toBe("conflict");
  await vi.advanceTimersByTimeAsync(10_000);
  expect(api.keys().filter((k) => k.startsWith("PUT"))).toEqual([]);
});

test("editor: queued saves run one at a time, each with the hash the last one returned", async () => {
  let n = 0;
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "h0"),
    "PUT /projects/p1/draft": undefined,
    "PUT /projects/p1/file": () => new Promise((r) => setTimeout(() => r({ hash: `h${++n}`, history_id: null }), 300)),
    "POST /projects/p1/files/save-all": { saved: [], conflict: null },
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "v1\n");
  const first = ed.save("a.tex");
  await vi.advanceTimersByTimeAsync(0); // its PUT is in flight
  ed.setText("a.tex", "v2\n");
  const second = ed.save("a.tex");
  const third = ed.save("a.tex");
  const all = ed.saveAll();
  await vi.advanceTimersByTimeAsync(2000);
  expect(await Promise.all([first, second, third, all])).toEqual(["saved", "saved", "saved", "saved"]);
  const puts = api.calls.filter((c) => c.key === "PUT /projects/p1/file").map((c) => c.body as { content: string; base_hash: string });
  expect(puts.map((p) => [p.content, p.base_hash])).toEqual([
    ["v1\n", "h0"],
    ["v2\n", "h1"],
  ]);
  expect(api.keys()).not.toContain("POST /projects/p1/files/save-all");
  expect(useEditor.getState().tabs[0]).toMatchObject({ state: "normal", unsaved: false, baseHash: "h2" });
});

/** Opens a.tex with a draft request in flight (slow) and newer text pending, so a save waits in discard(). */
async function savingWhileDraftInFlight(extra: Record<string, unknown> = {}) {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "PUT /projects/p1/draft": slow(500, undefined),
    "PUT /projects/p1/file": { hash: "ha2", history_id: null },
    ...extra,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "A1\n");
  await vi.advanceTimersByTimeAsync(1000); // draft "A1" in flight until 1.5 s
  ed.setText("a.tex", "A12\n"); // pending
  return api;
}
const draftBodies = (api: ReturnType<typeof mockApi>) =>
  api.calls.filter((c) => c.key === "PUT /projects/p1/draft").map((c) => (c.body as { content: string }).content);

test("editor: a save that finds its tab deleted keeps the pending draft", async () => {
  const api = await savingWhileDraftInFlight();
  const result = useEditor.getState().save("a.tex");
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, state: "deleted" as const })) }));
  await vi.advanceTimersByTimeAsync(600);
  expect(await result).toBe("conflict");
  await vi.advanceTimersByTimeAsync(2000);
  expect(draftBodies(api)).toEqual(["A1\n", "A12\n"]);
  expect(api.keys()).not.toContain("PUT /projects/p1/file");
});

test("editor: a save whose tab closes meanwhile keeps the pending draft", async () => {
  const api = await savingWhileDraftInFlight();
  const result = useEditor.getState().save("a.tex");
  useEditor.getState().close("a.tex");
  await vi.advanceTimersByTimeAsync(600);
  await result;
  await vi.advanceTimersByTimeAsync(2000);
  expect(draftBodies(api)).toEqual(["A1\n", "A12\n"]);
});

test("editor: saveAll whose tab closes meanwhile keeps the pending draft", async () => {
  const api = await savingWhileDraftInFlight({ "POST /projects/p1/files/save-all": { saved: [], conflict: null } });
  const result = useEditor.getState().saveAll();
  useEditor.getState().close("a.tex");
  await vi.advanceTimersByTimeAsync(600);
  await result;
  await vi.advanceTimersByTimeAsync(2000);
  expect(draftBodies(api)).toEqual(["A1\n", "A12\n"]);
});

test("editor: a save that returns after its tab closed updates the kept copy's hash", async () => {
  mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": undefined,
    "PUT /projects/p1/file": slow(300, { hash: "ha2", history_id: null }),
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "A1\n");
  const result = ed.save("a.tex");
  await vi.advanceTimersByTimeAsync(0);
  ed.setText("a.tex", "A12\n"); // typed during the save
  ed.close("a.tex");
  await vi.advanceTimersByTimeAsync(400);
  expect(await result).toBe("saved");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A12\n", baseHash: "ha2", unsaved: true });
});

test("editor: a failed drafts lookup opens the tab unchecked; no draft goes until Retry has checked", async () => {
  let draftsOk = false;
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/drafts": () =>
      draftsOk ? [draft("a.tex", "A draft\n", "ha")] : new Response(JSON.stringify({ code: "io_error", message: "x" }), { status: 500 }),
    "PUT /projects/p1/draft": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A\n", unsaved: false, state: "unchecked" });
  // Typing can't reach a draft that might overwrite the stored one.
  useEditor.getState().setText("a.tex", "typed\n");
  await vi.advanceTimersByTimeAsync(10_000);
  expect(api.keys().filter((k) => k.startsWith("PUT"))).toEqual([]);
  expect(useEditor.getState().tabs[0].text).toBe("A\n");

  draftsOk = true;
  await useEditor.getState().recheck("a.tex");
  expect(useEditor.getState().tabs).toHaveLength(1);
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A draft\n", baseHash: "ha", unsaved: true, state: "normal" });
});

test("editor: a closed unsaved copy whose file changed meanwhile reopens as conflict", async () => {
  let disk = file("a.tex", "A\n", "ha");
  mockApi({
    "GET /projects/p1/file?path=a.tex": () => disk,
    "GET /projects/p1/drafts": [],
    "PUT /projects/p1/draft": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  ed.setText("a.tex", "A mine\n");
  ed.close("a.tex");
  disk = file("a.tex", "A theirs\n", "hb");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A mine\n", baseHash: "ha", unsaved: true, state: "conflict" });
});

test("editor: a stored draft equal to the file is deleted and the tab opens clean", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/drafts": [draft("a.tex", "A\n", "h-old")],
    "DELETE /projects/p1/draft?path=a.tex": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ text: "A\n", baseHash: "ha", unsaved: false, state: "normal" });
  expect(api.keys()).toContain("DELETE /projects/p1/draft?path=a.tex");
});

test("editor: Retry on an unchecked tab whose file is gone shows the deleted view with a draft, or closes without one", async () => {
  let gone = false;
  let drafts: unknown = new Response("{}", { status: 500 });
  mockApi({
    "GET /projects/p1/file?path=a.tex": () =>
      gone ? new Response(JSON.stringify({ code: "not_found", message: "File not found" }), { status: 404 }) : file("a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=b.tex": () =>
      gone ? new Response(JSON.stringify({ code: "not_found", message: "File not found" }), { status: 404 }) : file("b.tex", "B\n", "hb"),
    "GET /projects/p1/drafts": () => drafts,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  expect(useEditor.getState().tabs.map((t) => t.state)).toEqual(["unchecked", "unchecked"]);
  gone = true;
  drafts = [draft("a.tex", "A draft\n", "ha")];
  await useEditor.getState().recheck("a.tex");
  expect(useEditor.getState().tabs[0]).toMatchObject({ path: "a.tex", text: "A draft\n", unsaved: true, state: "deleted" });
  await useEditor.getState().recheck("b.tex");
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["a.tex"]);
});

test("editor: a closed tab with unsaved edits is listed as unsaved, and saveAll saves it from the kept copy", async () => {
  const api = mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=b.tex": file("b.tex", "B\n", "hb"),
    "PUT /projects/p1/draft": undefined,
    "POST /projects/p1/files/save-all": { saved: [{ path: "a.tex", hash: "ha2", history_id: null }, { path: "b.tex", hash: "hb2", history_id: null }], conflict: null },
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  ed.setText("a.tex", "A2\n");
  ed.setText("b.tex", "B2\n");
  ed.close("b.tex");
  expect(useEditor.getState().closedUnsaved).toEqual(["b.tex"]);

  expect(await useEditor.getState().saveAll()).toBe("saved");
  expect(api.calls.find((c) => c.key === "POST /projects/p1/files/save-all")?.body).toEqual({
    files: [
      { path: "a.tex", content: "A2\n", base_hash: "ha", encoding: "utf-8", eol: "lf" },
      { path: "b.tex", content: "B2\n", base_hash: "hb", encoding: "utf-8", eol: "lf" },
    ],
  });
  expect(useEditor.getState().closedUnsaved).toEqual([]);
  await useEditor.getState().open("b.tex"); // saved: it opens from the disk
  expect(useEditor.getState().tabs.find((t) => t.path === "b.tex")).toMatchObject({ unsaved: false });
});

test("editor: a 409 for a closed unsaved tab during saveAll reopens it in the conflict view", async () => {
  mockApi({
    "GET /projects/p1/file?path=a.tex": file("a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=b.tex": file("b.tex", "B\n", "hb"),
    "PUT /projects/p1/draft": undefined,
    "POST /projects/p1/files/save-all": { saved: [], conflict: { path: "b.tex", disk_hash: "hb9" } },
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("a.tex");
  await ed.open("b.tex");
  ed.setText("b.tex", "B mine\n");
  ed.close("b.tex");
  expect(await useEditor.getState().saveAll()).toBe("conflict");
  await vi.advanceTimersByTimeAsync(0);
  const s = useEditor.getState();
  expect(s.tabs.find((t) => t.path === "b.tex")).toMatchObject({ text: "B mine\n", unsaved: true, state: "conflict" });
  expect(s.active).toBe("b.tex");
});

test("editor: retarget moves clean and unsaved tabs under a renamed folder", async () => {
  mockApi({
    "GET /projects/p1/file?path=ch/a.tex": file("ch/a.tex", "A\n", "ha"),
    "GET /projects/p1/file?path=ch/b.tex": file("ch/b.tex", "B\n", "hb"),
    "GET /projects/p1/file?path=ch/c.tex": file("ch/c.tex", "C\n", "hc"),
    "PUT /projects/p1/draft": undefined,
    "DELETE /projects/p1/draft?path=ch/b.tex": undefined,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("ch/a.tex");
  await ed.open("ch/b.tex");
  await ed.open("ch/c.tex");
  ed.setText("ch/b.tex", "B2\n");
  useEditor.getState().retarget("ch", "parts");
  expect(useEditor.getState().tabs.map((t) => t.path)).toEqual(["parts/a.tex", "parts/b.tex", "parts/c.tex"]);
  expect(useEditor.getState().tabs[1]).toMatchObject({ text: "B2\n", unsaved: true });
  expect(useEditor.getState().active).toBe("parts/c.tex");
  expect(useEditor.getState().closedUnsaved).toEqual([]);
});

test("editor: a file OneDrive can't fetch says so", async () => {
  mockApi({
    "GET /projects/p1/file?path=chap.tex": new Response(
      JSON.stringify({ code: "cloud_file_unavailable", message: "x", detail: { path: "chap.tex" } }),
      { status: 503 },
    ),
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("chap.tex");
  expect(useEditor.getState().error).toBe(
    "Couldn't open chap.tex: it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.",
  );
});

test("editor: a save OneDrive can't complete says so once", async () => {
  const cloud = () =>
    new Response(
      JSON.stringify({
        code: "cloud_file_unavailable",
        message: "chap.tex is only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again.",
        detail: { path: "chap.tex" },
      }),
      { status: 503 },
    );
  mockApi({
    "GET /projects/p1/file?path=chap.tex": file("chap.tex", "C\n", "hc"),
    "PUT /projects/p1/file": cloud,
    "POST /projects/p1/files/save-all": cloud,
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.open("chap.tex");
  ed.setText("chap.tex", "C2\n");
  await expect(ed.save("chap.tex")).rejects.toThrow();
  expect(useEditor.getState().error).toBe(
    "Couldn't save chap.tex: it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again. Your text is kept as a draft.",
  );
  await expect(ed.saveAll()).rejects.toThrow();
  expect(useEditor.getState().error).toBe(
    "Couldn't save chap.tex: it's only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again. Your text is kept as drafts.",
  );
});

test("editor: goTo sets a jump that flashes only when asked to", async () => {
  mockApi({
    "GET /projects/p1/file?path=main.tex": file("main.tex", "a\nb\n", "h1"),
  });
  const ed = useEditor.getState();
  ed.enter("p1");
  await ed.goTo("main.tex", 2);
  expect(useEditor.getState().jump).toEqual({ path: "main.tex", line: 2 });
  await ed.goTo("main.tex", 2, { flash: true });
  expect(useEditor.getState().jump).toEqual({ path: "main.tex", line: 2, flash: true });
});
