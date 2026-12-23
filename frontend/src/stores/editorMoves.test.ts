import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { events } from "../api/events";
import { useAgent } from "../agent/store";
import { mockApi } from "../test/mockApi";
import { fakeEvents } from "../test/socket";
import { useNotices } from "../screens/Notices";
import { useBuild } from "./build";
import { useConnection } from "./connection";
import { useEditor, type Tab } from "./editor";
import { movedPath } from "./editorShared";
import { useProjects } from "./projects";
import { mainFile, project } from "../test/fixtures";
import { currentResolve, goToProblem, syncMarkers } from "../problems";

type Body = { path: string; content: string; base_hash: string | null };
type Emit = ReturnType<typeof fakeEvents>["emit"];
let emit: Emit;

beforeEach(() => {
  vi.useFakeTimers();
  useConnection.getState().reportSuccess();
  useAgent.setState({ outside: [], changes: [] });
  useNotices.setState({ items: [] });
  emit = fakeEvents().emit;
});
afterEach(() => {
  useEditor.getState().leave();
  useBuild.getState().leave();
  events.disconnect();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const PATHS = ["a.tex", "b.tex", "main.tex", "ch/a.tex", "ch/b.tex", "parts/a.tex", "parts/b.tex", "sub/a.tex", "sub/main.tex", "A.tex", "sub/A.tex"];
const hashOf = (text: string) => `h:${text}`;
const failure = (status: number, code: string) => new Response(JSON.stringify({ code, message: code }), { status });
const wait = (ms = 0) => vi.advanceTimersByTimeAsync(ms);

/**
 * The backend's files and drafts, by path. A save answers as the real one does: 409 when the file isn't what the
 * request was based on (gone included). `delay` holds back the answer to a request ("PUT draft", "PUT file", …), and
 * `late` the request itself. `move` renames files and drafts, writes `edits` and sends the event.
 */
function backend(files: Record<string, string>, drafts: Record<string, string> = {}) {
  const delay: Record<string, number> = {};
  const late: Record<string, number> = {};
  const slow = async <T,>(kind: string, act: () => T): Promise<T> => {
    if (late[kind]) await new Promise((r) => setTimeout(r, late[kind]));
    const out = act();
    if (delay[kind]) await new Promise((r) => setTimeout(r, delay[kind]));
    return out;
  };
  const save = (b: Body) => {
    const now = b.path in files ? hashOf(files[b.path]) : null;
    if (now !== b.base_hash) return null;
    files[b.path] = b.content;
    delete drafts[b.path];
    return hashOf(b.content);
  };
  const routes: Record<string, unknown> = {
    "GET /projects/p1/drafts": () =>
      slow("GET drafts", () => Object.entries(drafts).map(([path, content]) => ({ path, content, base_hash: hashOf(files[path] ?? ""), saved_at: "t" }))),
    "PUT /projects/p1/draft": (b: unknown) => slow("PUT draft", () => void (drafts[(b as Body).path] = (b as Body).content)),
    "PUT /projects/p1/file": (b: unknown) =>
      slow("PUT file", () => {
        const hash = save(b as Body);
        return hash === null ? failure(409, "conflict") : { hash, history_id: null };
      }),
    "POST /projects/p1/files/save-all": (b: unknown) =>
      slow("save-all", () => {
        const list = (b as { files: Body[] }).files;
        const stale = list.find((f) => (f.path in files ? hashOf(files[f.path]) : null) !== f.base_hash);
        if (stale) return { saved: [], conflict: { path: stale.path, disk_hash: null } };
        return { saved: list.map((f) => ({ path: f.path, hash: save(f), history_id: null })), conflict: null };
      }),
    "GET /projects/p1/builds?limit=20": [],
  };
  for (const p of PATHS) {
    routes[`GET /projects/p1/file?path=${p}`] = () =>
      slow("GET file", () =>
        p in files ? { path: p, content: files[p], hash: hashOf(files[p]), encoding: "utf-8", eol: "lf", warnings: [] } : failure(404, "not_found"),
      );
    routes[`DELETE /projects/p1/draft?path=${p}`] = () => slow("DELETE draft", () => void delete drafts[p]);
  }
  const api = mockApi(routes);
  /** What happens on disk; the event may come later. */
  const rename = (from: string, to: string, edits: Record<string, string> = {}) => {
    for (const held of [files, drafts])
      for (const p of Object.keys(held)) {
        if (p !== from && !p.startsWith(`${from}/`)) continue;
        held[to + p.slice(from.length)] = held[p];
        delete held[p];
      }
    Object.assign(files, edits);
    return { project_id: "p1", moves: [{ from, to }], edited: Object.entries(edits).map(([path, text]) => ({ path, hash: hashOf(text) })) };
  };
  const move = (from: string, to: string, edits?: Record<string, string>) => emit("files.moved", rename(from, to, edits));
  return { api, files, drafts, delay, late, rename, move, routes };
}

const ed = () => useEditor.getState();
const tab = (path: string): Tab | undefined => ed().tabs.find((t) => t.path === path);
async function openAll(...paths: string[]) {
  ed().enter("p1");
  for (const p of paths) await ed().open(p);
}

test("movedPath: the item and what is below it, whatever the case and separators", () => {
  expect(movedPath("ch/a.tex", "ch", "parts")).toBe("parts/a.tex");
  expect(movedPath("CH\\sub/a.tex", "ch", "parts")).toBe("parts/sub/a.tex");
  expect(movedPath("a.tex", "a.tex", "sub/a.tex")).toBe("sub/a.tex");
  expect(movedPath("chapter/a.tex", "ch", "parts")).toBeNull();
  expect(movedPath("ch", "ch/a.tex", "a.tex")).toBeNull();
  // Only the case changes; once changed, nothing is left to do.
  expect(movedPath("a.tex", "a.tex", "A.tex")).toBe("A.tex");
  expect(movedPath("A.tex", "a.tex", "A.tex")).toBeNull();
});

test("files.moved retargets clean, unsaved and kept closed tabs", async () => {
  const b = backend({ "ch/a.tex": "A\n", "ch/b.tex": "B\n", "main.tex": "M\n" });
  await openAll("ch/a.tex", "ch/b.tex", "main.tex");
  ed().setText("main.tex", "M2\n");
  ed().close("main.tex");
  ed().setText("ch/b.tex", "B2\n");
  ed().setView("ch/a.tex", { cursor: { line: 1, column: 2 }, scrollTop: 40 });
  ed().setView("ch/b.tex", { cursor: { line: 2, column: 1 }, scrollTop: 70 });
  ed().activate("ch/b.tex");
  useEditor.setState({ jump: { path: "ch/b.tex", line: 2 } });

  b.move("ch", "parts");
  b.move("main.tex", "sub/main.tex");
  await wait();
  expect(ed().tabs).toHaveLength(2);
  expect(tab("parts/a.tex")).toMatchObject({ text: "A\n", unsaved: false, state: "normal", cursor: { line: 1, column: 2 }, scrollTop: 40 });
  expect(tab("parts/b.tex")).toMatchObject({ text: "B2\n", unsaved: true, state: "normal", diskChanged: false, cursor: { line: 2, column: 1 }, scrollTop: 70 });
  expect(ed().active).toBe("parts/b.tex");
  expect(ed().jump).toEqual({ path: "parts/b.tex", line: 2 });
  expect(ed().closedUnsaved).toEqual(["sub/main.tex"]);
  await ed().open("sub/main.tex");
  expect(tab("sub/main.tex")).toMatchObject({ text: "M2\n", unsaved: true, state: "normal" });
});

test("an unsaved tab's draft goes to the new path", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  b.move("a.tex", "sub/a.tex");
  await wait();
  expect(b.api.keys()).toContain("DELETE /projects/p1/draft?path=a.tex");
  await wait(10_000);
  const puts = b.api.calls.filter((c) => c.key === "PUT /projects/p1/draft").map((c) => c.body);
  expect(puts).toEqual([expect.objectContaining({ path: "sub/a.tex", content: "A2\n", base_hash: hashOf("A\n") })]);
  expect(b.drafts).toEqual({ "sub/a.tex": "A2\n" });
});

test("a draft request for the old path that is in flight leaves nothing there", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.late["PUT draft"] = 500; // the backend handles it after the move
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  await wait(1000); // sent
  ed().setText("a.tex", "A23\n"); // pending
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  expect(b.drafts).toEqual({ "sub/a.tex": "A23\n" });
});

test("a kept closed tab's draft in flight goes to the new path too", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.late["PUT draft"] = 500;
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  ed().close("a.tex"); // sends it
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  expect(b.drafts).toEqual({ "sub/a.tex": "A2\n" });
});

test("a rename of the case only keeps the one draft both names share", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  b.move("a.tex", "A.tex");
  await wait(10_000);
  expect(tab("A.tex")).toMatchObject({ text: "A2\n", unsaved: true });
  expect(b.drafts).toEqual({ "A.tex": "A2\n" });
  expect(b.api.keys().filter((k) => k.startsWith("DELETE"))).toEqual([]);
});

test("the same move applied twice changes nothing the second time", async () => {
  const b = backend({ "ch/a.tex": "A\n", "ch/b.tex": "B\n" });
  await openAll("ch/a.tex", "ch/b.tex");
  ed().setText("ch/b.tex", "B2\n");
  const event = b.rename("ch", "parts");
  ed().retarget("ch", "parts"); // as FileTree does after its request
  await wait();
  const before = { tabs: ed().tabs, active: ed().active, drafts: { ...b.drafts }, sent: b.api.keys().filter((k) => !k.startsWith("GET")) };
  emit("files.moved", event);
  await wait(10_000);
  expect(ed().tabs).toEqual(before.tabs);
  expect(ed().active).toBe(before.active);
  expect(b.drafts).toEqual(before.drafts);
  expect(b.api.keys().filter((k) => !k.startsWith("GET"))).toEqual(before.sent);
});

const changed = (path: string, change: string, hash: string | null = null) => emit("file.changed", { project_id: "p1", path, hash, change });

test.each([false, true])("a deleted event before files.moved is put right (unsaved: %s)", async (unsaved) => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  if (unsaved) ed().setText("a.tex", "A2\n");
  const event = b.rename("a.tex", "sub/a.tex");
  changed("a.tex", "deleted");
  expect(tab("a.tex")?.state).toBe("deleted");
  emit("files.moved", event);
  await wait();
  expect(ed().tabs).toHaveLength(1);
  expect(tab("sub/a.tex")).toMatchObject({ state: "normal", unsaved, text: unsaved ? "A2\n" : "A\n" });
});

test("a deleted event after it changes nothing", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  b.move("a.tex", "sub/a.tex");
  await wait();
  const before = ed().tabs;
  changed("a.tex", "deleted");
  changed("sub/a.tex", "added", hashOf("A\n"));
  await wait();
  expect(ed().tabs).toEqual(before);
});

test("a file that was gone before its folder moved is still shown as deleted", async () => {
  const b = backend({ "ch/a.tex": "A\n", "ch/b.tex": "B\n" });
  await openAll("ch/a.tex");
  delete b.files["ch/a.tex"];
  changed("ch/a.tex", "deleted");
  b.move("ch", "parts");
  await wait();
  expect(tab("parts/a.tex")).toMatchObject({ state: "deleted", text: "A\n" });
});

test("an edited file's clean tab reloads with no outside marks", async () => {
  const b = backend({ "a.tex": "A\n", "main.tex": "\\input{a}\n" });
  await openAll("a.tex", "main.tex");
  b.move("a.tex", "sub/a.tex", { "main.tex": "\\input{sub/a}\n" });
  await wait();
  expect(tab("main.tex")).toMatchObject({ text: "\\input{sub/a}\n", baseHash: hashOf("\\input{sub/a}\n"), unsaved: false, diskChanged: false, state: "normal" });
  expect(useAgent.getState().outside).toEqual([]);
});

test("one with unsaved typing is marked as changed on disk", async () => {
  const b = backend({ "a.tex": "A\n", "main.tex": "\\input{a}\n" });
  await openAll("main.tex");
  ed().setText("main.tex", "\\input{a} mine\n");
  b.move("a.tex", "sub/a.tex", { "main.tex": "\\input{sub/a}\n" });
  await wait();
  expect(tab("main.tex")).toMatchObject({ text: "\\input{a} mine\n", unsaved: true, diskChanged: true, state: "normal" });
});

test("another project's move is ignored", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  const before = ed().tabs;
  emit("files.moved", { project_id: "p2", moves: [{ from: "a.tex", to: "sub/a.tex" }], edited: [{ path: "a.tex", hash: "x" }] });
  await wait(2000);
  expect(ed().tabs).toBe(before);
  expect(b.api.keys().filter((k) => k.includes("sub/"))).toEqual([]);
});

test("marks of another program's changes follow their file", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  b.files["a.tex"] = "A new\n";
  changed("a.tex", "modified", hashOf("A new\n"));
  await wait();
  expect(useAgent.getState().outside).toHaveLength(1);
  b.move("a.tex", "sub/a.tex");
  await wait();
  expect(useAgent.getState().outside.map((c) => c.path)).toEqual(["sub/a.tex"]);
});

// ---- A save or a load is going on ----------------------------------------------------------------

test("a save the backend finished before the move is taken over at the new path", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.delay["PUT file"] = 300; // written, the answer comes after the event
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  const result = ed().save("a.tex");
  await wait();
  b.drafts["a.tex"] = "older"; // moved along before the save could clear it
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  expect(await result).toBe("saved");
  expect(ed().tabs).toHaveLength(1);
  expect(tab("sub/a.tex")).toMatchObject({ text: "A2\n", unsaved: false, baseHash: hashOf("A2\n"), state: "normal" });
  expect(b.files).toEqual({ "sub/a.tex": "A2\n" });
  expect(b.drafts).toEqual({});
});

test("a save of the old path that comes too late is made again at the new one", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.late["PUT file"] = 300; // reaches the backend after the move: the old file is gone
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  const result = ed().save("a.tex");
  const queued = ed().save("a.tex");
  await wait();
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  expect([await result, await queued]).toEqual(["saved", "saved"]);
  expect(tab("sub/a.tex")).toMatchObject({ text: "A2\n", unsaved: false, baseHash: hashOf("A2\n"), state: "normal" });
  expect(b.files).toEqual({ "sub/a.tex": "A2\n" });
  expect(b.drafts).toEqual({});
});

test("text typed during such a save stays unsaved, with its draft at the new path", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.delay["PUT file"] = 300;
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  const result = ed().save("a.tex");
  await wait();
  ed().setText("a.tex", "A23\n");
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  await result;
  expect(tab("sub/a.tex")).toMatchObject({ text: "A23\n", unsaved: true, baseHash: hashOf("A2\n"), state: "normal" });
  expect(b.files).toEqual({ "sub/a.tex": "A2\n" });
  expect(b.drafts).toEqual({ "sub/a.tex": "A23\n" });
});

test("a save refused because the file had just moved is no conflict once files.moved comes", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "A2\n");
  const event = b.rename("a.tex", "sub/a.tex");
  expect(await ed().save("a.tex")).toBe("conflict");
  emit("files.moved", event);
  await wait();
  expect(tab("sub/a.tex")).toMatchObject({ text: "A2\n", unsaved: true, state: "normal" });
  expect(await ed().save("sub/a.tex")).toBe("saved");
  expect(b.files).toEqual({ "sub/a.tex": "A2\n" });
});

test("a file saved and then edited by the move shows the edited lines", async () => {
  const b = backend({ "a.tex": "A\n", "main.tex": "\\input{a}\n" });
  b.delay["PUT file"] = 300;
  await openAll("main.tex");
  ed().setText("main.tex", "\\input{a}\nmore\n");
  const result = ed().save("main.tex");
  await wait();
  b.move("a.tex", "sub/a.tex", { "main.tex": "\\input{sub/a}\nmore\n" });
  await wait(1000);
  expect(await result).toBe("saved");
  expect(tab("main.tex")).toMatchObject({ text: "\\input{sub/a}\nmore\n", unsaved: false, baseHash: hashOf("\\input{sub/a}\nmore\n") });
  expect(useAgent.getState().outside).toEqual([]);
});

test.each(["late", "delay"] as const)("Save all follows a move, open and closed tabs alike (%s)", async (when) => {
  const b = backend({ "ch/a.tex": "A\n", "ch/b.tex": "B\n", "main.tex": "M\n" });
  b[when]["save-all"] = 300;
  await openAll("ch/a.tex", "ch/b.tex", "main.tex");
  for (const t of ed().tabs) ed().setText(t.path, `${t.text}2\n`);
  ed().close("ch/b.tex");
  const result = ed().saveAll();
  await wait();
  b.move("ch", "parts");
  await wait(10_000);
  expect(await result).toBe("saved");
  expect(b.files).toEqual({ "parts/a.tex": "A\n2\n", "parts/b.tex": "B\n2\n", "main.tex": "M\n2\n" });
  expect(ed().tabs.map((t) => [t.path, t.unsaved, t.state])).toEqual([["parts/a.tex", false, "normal"], ["main.tex", false, "normal"]]);
  expect(ed().closedUnsaved).toEqual([]);
  expect(b.drafts).toEqual({});
});

test.each(["late", "delay"] as const)("a file that moves while it is being opened opens at its new path, with its draft (%s)", async (when) => {
  const b = backend({ "a.tex": "A\n" }, { "a.tex": "A draft\n" });
  b[when]["GET file"] = 300;
  ed().enter("p1");
  const opening = ed().open("a.tex");
  await wait();
  b.move("a.tex", "sub/a.tex");
  await wait(2000);
  await opening;
  expect(ed().tabs.map((t) => t.path)).toEqual(["sub/a.tex"]);
  expect(tab("sub/a.tex")).toMatchObject({ text: "A draft\n", unsaved: true, state: "normal" });
  expect(ed()).toMatchObject({ active: "sub/a.tex", error: null });
});

test("a file edited by a move while it is being opened opens with the edited lines", async () => {
  const b = backend({ "a.tex": "A\n", "main.tex": "\\input{a}\n" });
  b.delay["GET file"] = 300;
  ed().enter("p1");
  const opening = ed().open("main.tex");
  await wait();
  b.move("a.tex", "sub/a.tex", { "main.tex": "\\input{sub/a}\n" });
  await wait(2000);
  await opening;
  expect(tab("main.tex")).toMatchObject({ text: "\\input{sub/a}\n", unsaved: false });
});

test("a version restored while its file moves shows in the moved tab", async () => {
  const b = backend({ "a.tex": "A\n" });
  b.routes["GET /projects/p1/history/v1"] = { content: "old\n", encoding: "utf-8", eol: "lf", created_at: "t" };
  b.routes["POST /projects/p1/history/v1/restore"] = async () => {
    await new Promise((r) => setTimeout(r, 300));
    return { hash: hashOf("old\n") };
  };
  await openAll("a.tex");
  await ed().viewVersion("a.tex", "v1");
  const result = ed().restoreVersion("a.tex");
  await wait();
  b.move("a.tex", "sub/a.tex");
  await wait();
  b.files["sub/a.tex"] = "old\n";
  await wait(1000);
  expect(await result).toBe("saved");
  expect(ed().tabs).toHaveLength(1);
  expect(tab("sub/a.tex")).toMatchObject({ text: "old\n", baseHash: hashOf("old\n"), state: "normal", unsaved: false });
});

test("Take the file and Retry read again when files move meanwhile", async () => {
  const b = backend({ "a.tex": "theirs\n", "main.tex": "\\input{a}\n" });
  await openAll("a.tex", "main.tex");
  ed().setText("a.tex", "mine\n");
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, ...(t.path === "a.tex" ? { state: "conflict" as const, baseHash: "older" } : { state: "unchecked" as const }) })) }));
  b.delay["GET file"] = 300;
  const jobs = [ed().takeFile("a.tex"), ed().recheck("main.tex")];
  await wait();
  b.move("a.tex", "sub/a.tex", { "main.tex": "\\input{sub/a}\n" });
  await wait(5000);
  await Promise.all(jobs);
  expect(tab("sub/a.tex")).toMatchObject({ text: "theirs\n", unsaved: false, state: "normal" });
  expect(tab("main.tex")).toMatchObject({ text: "\\input{sub/a}\n", unsaved: false, state: "normal" });
  expect(b.drafts).toEqual({});
});

// ---- The new path is open already ----------------------------------------------------------------

test("a moved file takes the place of the open file it replaced", async () => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("a.tex", "sub/a.tex");
  delete b.files["sub/a.tex"];
  b.move("a.tex", "sub/a.tex");
  await wait();
  expect(ed().tabs.map((t) => [t.path, t.text])).toEqual([["sub/a.tex", "A\n"]]);
  expect(ed().active).toBe("sub/a.tex");
});

// Windows sees one file in both spellings; after a replacement it has the moved file's.
test("a moved file takes the place of the open file it replaced under another spelling", async () => {
  const b = backend({ "A.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("A.tex", "sub/a.tex");
  delete b.files["sub/a.tex"];
  b.move("A.tex", "sub/A.tex");
  await wait();
  expect(ed().tabs.map((t) => [t.path, t.text, t.state])).toEqual([["sub/A.tex", "A\n", "normal"]]);
  expect(ed().active).toBe("sub/A.tex");
});

test("an open file replaced under another spelling takes the new one, so that it isn't opened twice", async () => {
  const b = backend({ "A.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("sub/a.tex");
  delete b.files["sub/a.tex"];
  b.move("A.tex", "sub/A.tex");
  await wait();
  await ed().open("sub/A.tex");
  expect(ed().tabs.map((t) => [t.path, t.text, t.state])).toEqual([["sub/A.tex", "A\n", "normal"]]);
  expect(ed().active).toBe("sub/A.tex");
});

test.each([false, true])("typing in a file replaced under another spelling loses neither text (tab closed: %s)", async (closed) => {
  const b = backend({ "A.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("A.tex", "sub/a.tex");
  ed().setText("A.tex", "A2\n");
  ed().setText("sub/a.tex", "old mine\n");
  if (closed) ed().close("sub/a.tex");
  delete b.files["sub/a.tex"];
  b.move("A.tex", "sub/A.tex");
  await wait(10_000);
  expect(tab("A.tex")).toMatchObject({ text: "A2\n", unsaved: true, state: "deleted" });
  if (closed) await ed().open("sub/A.tex");
  expect(tab("sub/A.tex")).toMatchObject({ text: "old mine\n", unsaved: true });
  expect(ed().tabs).toHaveLength(2);
});

test("an open file replaced by one that isn't open reloads with no marks", async () => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("sub/a.tex");
  delete b.files["sub/a.tex"];
  b.move("a.tex", "sub/a.tex");
  await wait();
  expect(tab("sub/a.tex")).toMatchObject({ text: "A\n", unsaved: false });
  expect(useAgent.getState().outside).toEqual([]);
});

test("typing in the replaced file at the last moment loses neither text", async () => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("a.tex", "sub/a.tex");
  ed().setText("a.tex", "A2\n");
  ed().setText("sub/a.tex", "old mine\n");
  delete b.files["sub/a.tex"];
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  expect(tab("sub/a.tex")).toMatchObject({ text: "old mine\n", unsaved: true, diskChanged: true });
  expect(tab("a.tex")).toMatchObject({ text: "A2\n", unsaved: true, state: "deleted" });
  expect(b.drafts).toEqual({ "sub/a.tex": "old mine\n", "a.tex": "A2\n" });
});

// ---- Problems ------------------------------------------------------------------------------------

test.each(["loaded", "on their way"])("problems shown for the moved file open it at its new path (%s)", async (when) => {
  const b = backend({ "ch/a.tex": "A\nx\n", "main.tex": "M\n" });
  const root = mainFile();
  useProjects.setState({ projects: [project({ main_files: [root], selected: { root_id: root.id, profile_id: root.profiles[0].id } })], current: "p1" });
  const row = {
    id: "b1", status: "failed", failure_code: null, created_at: "2026-12-23T10:00:00Z", started_at: null, finished_at: "2026-12-23T10:00:01Z",
    error_count: 1, warning_count: 0, has_pdf: false, root_id: root.id, profile_id: root.profiles[0].id,
  };
  const problem = (file: string) => ({ severity: "error", category: "latex_error", file, line: 2, message: "x", raw_excerpt: "", detail: null });
  b.routes["GET /projects/p1/builds?limit=20"] = [row];
  b.routes["GET /builds/b1/log"] = () => new Response("log", { status: 200 });
  b.routes["GET /builds/b1/problems"] = async () => {
    if (when !== "loaded") await new Promise((r) => setTimeout(r, 300));
    return [problem("./ch/a.tex"), problem("main.tex")];
  };
  ed().enter("p1");
  await useBuild.getState().enter("p1");
  await wait();
  const kept = useBuild.getState().problems[1];
  b.move("ch", "parts");
  await wait(1000);
  const { problems } = useBuild.getState();
  expect(problems.map((p) => p.file)).toEqual(["parts/a.tex", "main.tex"]);
  if (when === "loaded") expect(problems[1]).toBe(kept);

  await ed().open("parts/a.tex");
  expect(currentResolve()(problems[0].file!)).toBe("parts/a.tex");
  goToProblem(problems[0]);
  await wait();
  expect(ed().active).toBe("parts/a.tex");
  expect(ed().jump).toEqual({ path: "parts/a.tex", line: 2 });
});

// ---- Recreate while the file moves ---------------------------------------------------------------

const RECREATED = "a.tex moved to sub/a.tex while it was being recreated. Your text was also written to a.tex.";

/** a.tex with unsaved text, moved on disk; the window has only heard that it was deleted. */
async function movedUnheard(edits?: Record<string, string>) {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "mine\n");
  const event = b.rename("a.tex", "sub/a.tex", edits);
  changed("a.tex", "deleted");
  return { b, event };
}

test.each([
  ["the answer comes after the event", 300],
  ["the answer comes before the event", 0],
])("Recreate of a file that had moved keeps the text unsaved at the new path (%s)", async (_when, delay) => {
  const { b, event } = await movedUnheard();
  b.delay["PUT file"] = delay;
  const result = ed().recreate("a.tex");
  await wait();
  expect(b.files).toEqual({ "a.tex": "mine\n", "sub/a.tex": "A\n" });
  emit("files.moved", event);
  changed("sub/a.tex", "added", hashOf("A\n")); // the watcher's word on the new path comes too
  await wait(10_000);
  await result;
  expect(ed().tabs).toHaveLength(1);
  expect(tab("sub/a.tex")).toMatchObject({ text: "mine\n", unsaved: true, baseHash: hashOf("A\n"), state: "normal", diskChanged: false });
  expect(b.files).toEqual({ "a.tex": "mine\n", "sub/a.tex": "A\n" });
  expect(b.drafts).toEqual({ "sub/a.tex": "mine\n" });
  expect(useNotices.getState().items.map((n) => n.text)).toEqual([RECREATED]);
  b.delay["PUT file"] = 0;
  expect(await ed().save("sub/a.tex")).toBe("saved");
  expect(b.files["sub/a.tex"]).toBe("mine\n");
});

test("Recreate whose request comes after the event saves at the new path only", async () => {
  const { b, event } = await movedUnheard();
  b.late["PUT draft"] = 300; // the save waits for this draft
  ed().setText("a.tex", "mine\n");
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, state: "normal" as const })) }));
  ed().setText("a.tex", "mine 2\n");
  await wait(1000);
  changed("a.tex", "deleted");
  const result = ed().recreate("a.tex");
  await wait();
  emit("files.moved", event);
  await wait(10_000);
  expect(await result).toBe("saved");
  expect(b.files).toEqual({ "sub/a.tex": "mine 2\n" });
  expect(tab("sub/a.tex")).toMatchObject({ text: "mine 2\n", unsaved: false, state: "normal" });
  expect(b.drafts).toEqual({});
  expect(useNotices.getState().items).toEqual([]);
});

test("a file that was recreated and is moved later just moves, with the lines the move changed", async () => {
  const b = backend({ "a.tex": "A\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "mine\n");
  delete b.files["a.tex"];
  changed("a.tex", "deleted");
  expect(await ed().recreate("a.tex")).toBe("saved");
  b.move("a.tex", "sub/a.tex", { "sub/a.tex": "mine, edited\n" });
  await wait(10_000);
  expect(tab("sub/a.tex")).toMatchObject({ text: "mine, edited\n", unsaved: false, state: "normal" });
  expect(useNotices.getState().items).toEqual([]);
});

// ---- The tab a save was for ----------------------------------------------------------------------

test.each(["save", "saveAll"] as const)("%s gives its hash to the tab it sent, not to another at the new path", async (how) => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n" });
  b.delay["PUT file"] = b.delay["save-all"] = 300;
  await openAll("a.tex", "sub/a.tex");
  ed().setText("a.tex", "A2\n");
  const result = how === "save" ? ed().save("a.tex") : ed().saveAll();
  await wait();
  ed().setText("sub/a.tex", "old mine\n"); // at the last moment, in the file that is replaced
  delete b.files["sub/a.tex"];
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  await result;
  expect(tab("sub/a.tex")).toMatchObject({ text: "old mine\n", unsaved: true, baseHash: hashOf("old\n") });
  expect(tab("a.tex")).toMatchObject({ text: "A2\n", state: "deleted" });
  expect(b.files).toEqual({ "sub/a.tex": "A2\n" });
  expect(b.drafts["sub/a.tex"]).toBe("old mine\n");
});

test("Take the file never takes it into another tab at the new path", async () => {
  const b = backend({ "a.tex": "theirs\n", "sub/a.tex": "old\n" });
  await openAll("a.tex", "sub/a.tex");
  ed().setText("a.tex", "mine\n");
  ed().setText("sub/a.tex", "old mine\n");
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => (t.path === "a.tex" ? { ...t, state: "conflict" as const, baseHash: "older" } : t)) }));
  b.delay["GET file"] = 300;
  const job = ed().takeFile("a.tex").catch(() => {});
  await wait();
  delete b.files["sub/a.tex"];
  b.move("a.tex", "sub/a.tex");
  await wait(10_000);
  await job;
  expect(tab("sub/a.tex")).toMatchObject({ text: "old mine\n", unsaved: true });
  expect(tab("a.tex")).toMatchObject({ text: "mine\n", unsaved: true });
  expect(b.drafts).toEqual({ "a.tex": "mine\n", "sub/a.tex": "old mine\n" });
});

test("Take the file keeps the stored draft when the read after a move fails", async () => {
  const b = backend({ "a.tex": "theirs\n", "b.tex": "B\n" });
  await openAll("a.tex");
  ed().setText("a.tex", "mine\n");
  await wait(2000);
  useEditor.setState((s) => ({ tabs: s.tabs.map((t) => ({ ...t, state: "conflict" as const, baseHash: "older" })) }));
  b.delay["GET file"] = 300;
  const failed = vi.fn();
  const job = ed().takeFile("a.tex").catch(failed);
  await wait();
  b.move("b.tex", "sub/a.tex"); // another file, but what was read may be old
  b.routes["GET /projects/p1/file?path=a.tex"] = () => failure(423, "file_locked");
  await wait(10_000);
  await job;
  expect(failed).toHaveBeenCalled();
  expect(tab("a.tex")).toMatchObject({ text: "mine\n", unsaved: true, state: "conflict" });
  expect(b.drafts).toEqual({ "a.tex": "mine\n" });
});

test("goTo puts the cursor on its line in a file that moves while it opens", async () => {
  const b = backend({ "a.tex": "A\nx\n" });
  b.delay["GET file"] = 300;
  ed().enter("p1");
  const going = ed().goTo("a.tex", 2, { flash: true });
  await wait();
  b.move("a.tex", "sub/a.tex");
  await wait(2000);
  await going;
  expect(ed().active).toBe("sub/a.tex");
  expect(ed().jump).toEqual({ path: "sub/a.tex", line: 2, flash: true });
});

test("marks the watcher caused on a replaced open file go when the move is told", async () => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n", "main.tex": "M\n" });
  await openAll("sub/a.tex", "main.tex");
  b.files["main.tex"] = "M2\n";
  changed("main.tex", "modified", hashOf("M2\n"));
  delete b.files["sub/a.tex"];
  const event = b.rename("a.tex", "sub/a.tex");
  changed("sub/a.tex", "modified", hashOf("A\n"));
  await wait();
  expect(useAgent.getState().outside.map((c) => c.path).sort()).toEqual(["main.tex", "sub/a.tex"]);
  emit("files.moved", event);
  await wait();
  expect(useAgent.getState().outside.map((c) => c.path)).toEqual(["main.tex"]);
});

test("no marks either when the watcher's word is still being looked at as the move is told", async () => {
  const b = backend({ "a.tex": "A\n", "sub/a.tex": "old\n" });
  await openAll("sub/a.tex");
  b.delay["GET file"] = 300;
  delete b.files["sub/a.tex"];
  const event = b.rename("a.tex", "sub/a.tex");
  changed("sub/a.tex", "modified", hashOf("A\n"));
  await wait(100);
  emit("files.moved", event);
  await wait(2000);
  expect(tab("sub/a.tex")).toMatchObject({ text: "A\n", unsaved: false });
  expect(useAgent.getState().outside).toEqual([]);
});

test("a move rebuilds the markers of the moved file only", async () => {
  const b = backend({ "ch/a.tex": "A\nx\n", "main.tex": "M\n" });
  await openAll("ch/a.tex", "main.tex");
  const problem = (file: string) => ({ severity: "error", category: "latex_error", file, line: 2, message: "x", raw_excerpt: "", detail: null });
  const stop = syncMarkers();
  useBuild.setState({ projectId: "p1", state: "failed", problems: [problem("ch/a.tex"), problem("main.tex")] });
  const before = ed().markers;
  expect(Object.keys(before).sort()).toEqual(["ch/a.tex", "main.tex"]);
  const [a, main] = useBuild.getState().problems;
  useBuild.setState({ problems: [{ ...a, file: "parts/a.tex" }, main] }); // as build.ts does
  b.move("ch", "parts");
  await wait();
  expect(Object.keys(ed().markers).sort()).toEqual(["main.tex", "parts/a.tex"]);
  expect(ed().markers["main.tex"]).toBe(before["main.tex"]); // the editor leaves them where their text went
  expect(ed().markers["parts/a.tex"]).toEqual([{ line: 2, severity: "error", message: "x" }]);
  // Another build's problems replace them all.
  useBuild.setState({ problems: [problem("main.tex")] });
  expect(Object.keys(ed().markers)).toEqual(["main.tex"]);
  expect(ed().markers["main.tex"]).not.toBe(before["main.tex"]);
  stop();
});
