import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { events } from "../../api/events";
import type { MoveBlock, MoveItem, MovePreview, MoveResult, MoveUnchecked } from "../../api/types";
import { mockApi } from "../../test/mockApi";
import { fakeEvents } from "../../test/socket";
import { useNotices } from "../Notices";
import { useMoveFiles } from "./MoveFiles";

beforeEach(() => useNotices.setState({ items: [] }));
afterEach(() => {
  events.disconnect();
  vi.unstubAllGlobals();
});

const PREVIEW = "POST /projects/p1/files/move/preview";
const MOVE = "POST /projects/p1/files/move";
const nothing: MoveUnchecked = { macro_paths: 0, cloud_only: [], unread: [], moved_styles: [], mentions: [] };
const preview = (over: Partial<MovePreview> = {}): MovePreview => ({
  items: [{ from: "plot.png", to: "figures/plot.png" }],
  clashes: [],
  edits: [],
  unfixable: [],
  unchecked: nothing,
  blocked: [],
  token: "t1",
  ...over,
});
const result = (over: Partial<MoveResult> = {}): MoveResult => ({
  moves: [{ from: "plot.png", to: "figures/plot.png" }],
  edited: [],
  kept_aside: [],
  unchecked: nothing,
  ...over,
});
const refusal = (status: number, code: string, detail: unknown = null, message = "from the backend") =>
  new Response(JSON.stringify({ code, message, detail }), { status });
const edit = { path: "main.tex", line: 14, before: "\\includegraphics{plot}", after: "\\includegraphics{figures/plot}" };
const clash = (from: string, over: { can_replace?: boolean; why_not?: string | null } = {}) => ({
  from,
  to: `figures/${from.split("/").pop()}`,
  can_replace: true,
  why_not: null,
  ...over,
});
/** Answers one after the other; the last one stays. */
const inTurn = (...answers: unknown[]) => () => (answers.length > 1 ? answers.shift() : answers[0]);

/** The hook with one button that starts `verb`. */
function show(routes: Record<string, unknown>, verb: "move" | "rename" = "move", paths = ["plot.png"], folder = "figures") {
  const api = mockApi(routes);
  const reload = vi.fn(async () => {});
  const done = vi.fn<(moved: MoveItem[] | null) => void>();
  const failed = vi.fn<(message: string) => void>();
  function Harness() {
    const moves = useMoveFiles("p1", reload);
    const start = () => (verb === "move" ? moves.move(paths, folder) : moves.rename("one.tex", "two.tex"));
    return (
      <>
        <button onClick={() => void start().then(done, (e: Error) => failed(e.message))}>Start</button>
        {moves.dialog}
      </>
    );
  }
  const view = render(<Harness />);
  const user = userEvent.setup();
  return {
    ...view,
    api,
    reload,
    done,
    failed,
    user,
    start: () => user.click(screen.getByRole("button", { name: "Start" })),
    /** By keyboard: a click in a dialog's first moments is not taken. */
    press: (name: string) => {
      act(() => screen.getByRole("button", { name }).focus());
      return user.keyboard("{Enter}");
    },
    sent: (key: string) => api.calls.filter((c) => c.key === key).map((c) => c.body as Record<string, unknown>),
  };
}
const notices = () => useNotices.getState().items;
const button = (name: string) => screen.queryByRole("button", { name });

test("a move with nothing to ask posts preview then move, and shows no dialog", async () => {
  const t = show({ [PREVIEW]: preview(), [MOVE]: result() });
  await t.start();
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([{ from: "plot.png", to: "figures/plot.png" }]));
  const items = [{ from: "plot.png", to: "figures/plot.png" }];
  expect(t.api.calls).toEqual([
    { key: PREVIEW, body: { items, on_clash: {} } },
    { key: MOVE, body: { items, on_clash: {}, update_paths: false, token: "t1" } },
  ]);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(t.reload).toHaveBeenCalledTimes(1);
  expect(notices()).toMatchObject([{ text: "plot.png moved to figures/.", persistent: false }]);
});

test("clashes are asked one at a time, then previewed again", async () => {
  const t = show(
    { [PREVIEW]: inTurn(preview({ clashes: [clash("a.png"), clash("b.png", { can_replace: false, why_not: "It is a main file." }), clash("c.png")] }), preview()), [MOVE]: result() },
    "move",
    ["a.png", "b.png", "c.png", "plot.png"],
  );
  await t.start();
  await screen.findByRole("dialog", { name: "a.png already exists" });
  await t.press("Replace");
  const second = await screen.findByRole("dialog", { name: "b.png already exists" });
  expect(within(second).queryByRole("button", { name: "Replace" })).not.toBeInTheDocument();
  expect(second).toHaveTextContent("It is a main file.");
  await t.user.click(screen.getByRole("checkbox", { name: "Apply to all remaining clashes" }));
  await t.press("Keep both");
  await waitFor(() => expect(t.done).toHaveBeenCalled());
  const on_clash = { "a.png": "replace", "b.png": "keep_both", "c.png": "keep_both" };
  expect(t.sent(PREVIEW).map((b) => b.on_clash)).toEqual([{}, on_clash]);
  expect(t.sent(MOVE).map((b) => b.on_clash)).toEqual([on_clash]);
});

test("Replace for all still asks about a file that can't be replaced", async () => {
  const t = show(
    { [PREVIEW]: inTurn(preview({ clashes: [clash("a.png"), clash("b.png", { can_replace: false, why_not: "It has unsaved edits." })] }), preview()), [MOVE]: result() },
    "move",
    ["a.png", "b.png"],
  );
  await t.start();
  await t.user.click(await screen.findByRole("checkbox"));
  await t.press("Replace");
  expect(await screen.findByRole("dialog", { name: "b.png already exists" })).toHaveTextContent("It has unsaved edits.");
  expect(screen.getByRole("checkbox")).not.toBeChecked();
  await t.press("Skip");
  await waitFor(() => expect(t.sent(MOVE).map((b) => b.on_clash)).toEqual([{ "a.png": "replace", "b.png": "skip" }]));
});

test("nothing is sent when every item is skipped", async () => {
  const t = show({ [PREVIEW]: inTurn(preview({ items: [], clashes: [clash("plot.png")] }), preview({ items: [] })) });
  await t.start();
  await screen.findByRole("dialog");
  await t.press("Skip");
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([]));
  expect(t.sent(MOVE)).toEqual([]);
  expect(notices().map((n) => n.text)).toEqual(["Nothing was moved."]);
});

test("a replacement that is no longer allowed is asked again", async () => {
  const t = show({
    [PREVIEW]: inTurn(
      preview({ clashes: [clash("plot.png")] }),
      refusal(400, "invalid_request", { path: "figures/plot.png" }),
      preview({ clashes: [clash("plot.png", { can_replace: false, why_not: "It has unsaved edits." })] }),
    ),
  });
  await t.start();
  await screen.findByRole("dialog");
  await t.press("Replace");
  expect(await screen.findByText(/It has unsaved edits\./)).toBeInTheDocument();
  expect(t.sent(PREVIEW).map((b) => b.on_clash)).toEqual([{}, { "plot.png": "replace" }, {}]);
});

const full = preview({
  items: [
    { from: "plot.png", to: "figures/plot.png" },
    { from: "logo.pdf", to: "figures/logo.pdf" },
  ],
  // The first two are two names on one line.
  edits: [edit, edit, { ...edit, path: "chapters/intro.tex", line: 3 }],
  unfixable: [{ path: "own.cls", line: 7, text: "\\includegraphics{logo}", reason: "Style files are not changed." }],
  unchecked: { macro_paths: 2, cloud_only: ["old.tex"], unread: ["locked.tex"], moved_styles: ["my.sty"], mentions: [{ path: "main.tex", line: 30, text: "\\addplot table {logo.pdf};" }] },
});

test("the preview dialog lists each line, and what can't be updated or checked", async () => {
  const t = show({ [PREVIEW]: full, [MOVE]: result({ unchecked: full.unchecked }) }, "move", ["plot.png", "logo.pdf"]);
  await t.start();
  const dialog = await screen.findByRole("dialog", { name: "Move 2 items to figures/" });
  const lines = within(within(dialog).getByRole("list", { name: "2 lines name these files:" })).getAllByRole("listitem");
  expect(lines).toHaveLength(2);
  expect(lines[0]).toHaveTextContent("main.tex:14");
  expect(lines[0]).toHaveTextContent("\\includegraphics{plot}");
  expect(lines[0]).toHaveTextContent("\\includegraphics{figures/plot}");
  expect(lines[1]).toHaveTextContent("chapters/intro.tex:3");
  const broken = within(within(dialog).getByRole("list", { name: "1 line will break and can't be updated:" })).getAllByRole("listitem");
  expect(broken).toHaveLength(1);
  expect(broken[0]).toHaveTextContent("own.cls:7");
  expect(broken[0]).toHaveTextContent("Style files are not changed.");
  expect(dialog).toHaveTextContent("Paths built by macros can't be checked.");
  for (const name of ["old.tex", "locked.tex", "my.sty", "Also named here, not updated: main.tex, line 30."]) expect(dialog).toHaveTextContent(name);
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  // What was said here is not said again.
  await t.press("Move and update");
  await waitFor(() => expect(notices().map((n) => n.text)).toEqual(["plot.png moved to figures/."]));
});

test.each([
  ["Move and update", [true]],
  ["Move only", [false]],
  ["Cancel", []],
])("%s sends update_paths: %s", async (name, sent) => {
  const t = show({ [PREVIEW]: preview({ edits: [edit] }), [MOVE]: result() });
  await t.start();
  await screen.findByRole("dialog", { name: "Move plot.png to figures/" });
  expect(screen.getByText("1 line names these files:")).toBeInTheDocument();
  await t.press(name);
  await waitFor(() => expect(t.done).toHaveBeenCalled());
  expect(t.sent(MOVE).map((b) => b.update_paths)).toEqual(sent);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("lines that only name a moved file open no dialog; the notice says where they are, a long list cut", async () => {
  const mentions = (n: number) => Array.from({ length: n }, (_, i) => ({ path: "main.tex", line: 12 + i, text: "x" }));
  const unchecked = (n: number) => ({ ...nothing, mentions: mentions(n) });
  const t = show({ [PREVIEW]: preview({ unchecked: unchecked(1) }), [MOVE]: inTurn(...[1, 5, 7].map((n) => result({ unchecked: unchecked(n) }))) });
  for (let i = 0; i < 3; i++) {
    await t.start();
    await waitFor(() => expect(t.done).toHaveBeenCalledTimes(i + 1));
  }
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  const five = "main.tex, line 12; main.tex, line 13; main.tex, line 14; main.tex, line 15; main.tex, line 16";
  expect(notices()).toMatchObject(
    ["main.tex, line 12", five, `${five}; and 2 more`].map((where) => ({
      text: `plot.png moved to figures/. Also named here, not updated: ${where}.`,
      persistent: true,
    })),
  );
});

test("with no line to update there is no Move and update", async () => {
  const t = show({ [PREVIEW]: preview({ unfixable: full.unfixable }) }, "move", ["plot.png"], "");
  await t.start();
  await screen.findByRole("dialog", { name: "Move plot.png to the project's top folder" });
  expect(button("Move and update")).toBeNull();
  expect(button("Move only")).toBeEnabled();
});

const block = (code: MoveBlock["code"], path: string | null, only_updates = false): MoveBlock => ({ code, path, only_updates });

test("a block on updates only disables Move and update and says why", async () => {
  const t = show({
    [PREVIEW]: preview({ edits: [edit], blocked: [block("agent_change", "main.tex", true), block("unsaved", "chapters/intro.tex", true)] }),
    [MOVE]: result(),
  });
  await t.start();
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Keep or undo the agent's change in main.tex first");
  expect(alert).toHaveTextContent("Save intro.tex first, then move.");
  expect(button("Move and update")).toBeDisabled();
  await t.press("Move only");
  await waitFor(() => expect(t.sent(MOVE).map((b) => b.update_paths)).toEqual([false]));
});

test.each([
  [block("unsaved", "chapters/one.tex"), "Save one.tex first, then move."],
  [block("window_silent", null), "Another MyLaTeX window isn't responding. Close it or try again."],
  [block("build", null), "Wait for the build to finish, or stop it."],
  [block("path_too_long", "chapters/one.tex"), "The new path of one.tex would be too long. Use a shorter name or folder."],
  [
    block("link", "chapters/data/shared"),
    "chapters/data/shared is a link. Links, and folders that hold one, can't be moved or renamed, and nothing can be moved into a link.",
  ],
])("any other block shows its message and no move button: %o", async (blocked, text) => {
  const t = show({ [PREVIEW]: preview({ edits: [edit], clashes: [clash("a.png")], blocked: [blocked] }) });
  await t.start();
  expect((await screen.findByRole("alert")).textContent).toBe(text);
  expect(screen.getByRole("dialog", { name: "Move plot.png to figures/" })).toBeInTheDocument();
  expect(button("Move and update")).toBeNull();
  expect(button("Move only")).toBeNull();
  await t.press("Cancel");
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([]));
  expect(t.sent(MOVE)).toEqual([]);
});

test.each(["move_changed", "move_blocked", "conflict", "target_exists"])(
  "%s previews again, and nothing more is sent until the user answers",
  async (code) => {
    const t = show({ [PREVIEW]: inTurn(preview({ token: "t1" }), preview({ token: "t2" })), [MOVE]: inTurn(refusal(409, code), result()) });
    await t.start();
    const dialog = await screen.findByRole("dialog", { name: "Move plot.png to figures/" });
    expect(dialog).toHaveTextContent("Something changed since the preview. Check it again.");
    await new Promise((r) => setTimeout(r, 50));
    expect(t.api.keys()).toEqual([PREVIEW, MOVE, PREVIEW]);
    await t.press("Move only");
    await waitFor(() => expect(t.done).toHaveBeenCalled());
    expect(t.sent(MOVE).map((b) => b.token)).toEqual(["t1", "t2"]);
  },
);

test("after move_changed a replacement is asked about again", async () => {
  const t = show({
    [PREVIEW]: (b: unknown) => (Object.keys((b as { on_clash: object }).on_clash).length ? preview() : preview({ clashes: [clash("plot.png")] })),
    [MOVE]: refusal(409, "move_changed"),
  });
  await t.start();
  await screen.findByRole("dialog", { name: "plot.png already exists" });
  await t.press("Replace");
  await waitFor(() => expect(t.api.keys()).toEqual([PREVIEW, PREVIEW, MOVE, PREVIEW]));
  expect(await screen.findByRole("dialog", { name: "plot.png already exists" })).toBeInTheDocument();
});

test("move_incomplete shows a dialog listing where each file is, which stays until closed", async () => {
  const detail = {
    files: [
      { path: "plot.png", now: "figures/plot.png" },
      { path: "main.tex", now: "main.tex" },
    ],
    drafts: [{ path: "a.tex", now: "figures/a.tex" }],
    tabs: true,
  };
  const t = show({ [PREVIEW]: preview(), [MOVE]: refusal(500, "move_incomplete", detail) });
  await t.start();
  const dialog = await screen.findByRole("dialog", { name: "The move couldn't be undone completely" });
  expect(within(dialog).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
    "plot.png: last seen at figures/plot.png.",
    "main.tex is in its place, but its old text couldn't be restored. The old text is in History.",
    "Unsaved work of a.tex: last seen under figures/a.tex.",
    "Some tabs may not open again the next time MyLaTeX starts.",
  ]);
  await waitFor(() => expect(t.reload).toHaveBeenCalled());
  act(() => within(dialog).getAllByRole("button", { name: "Close" })[1].focus());
  await t.user.keyboard("{Enter}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("move_incomplete is told in a notice that stays when the tree is no longer shown", async () => {
  let answer!: (r: Response) => void;
  const t = show({ [PREVIEW]: preview(), [MOVE]: () => new Promise((r) => (answer = r)) });
  await t.start();
  await waitFor(() => expect(t.api.keys()).toContain(MOVE));
  t.unmount();
  answer(refusal(500, "move_incomplete", { files: [{ path: "plot.png", now: "figures/plot.png" }], drafts: [], tabs: false }));
  await waitFor(() =>
    expect(notices()).toMatchObject([
      { text: "The move couldn't be undone completely", details: ["plot.png: last seen at figures/plot.png."], persistent: true },
    ]),
  );
});

test("the notice names what could not be checked when the dialog was not needed", async () => {
  const t = show({ [PREVIEW]: preview(), [MOVE]: result({ unchecked: full.unchecked }) });
  await t.start();
  await waitFor(() =>
    expect(notices()).toMatchObject([
      {
        text:
          "plot.png moved to figures/. Paths built by macros can't be checked. " +
          "Not searched for paths, because they are only in OneDrive: old.tex. " +
          "Not searched for paths, because they couldn't be read: locked.tex. " +
          "Lines that load these moved files aren't checked: my.sty. " +
          "Also named here, not updated: main.tex, line 30.",
        persistent: true,
      },
    ]),
  );
});

test("a replaced file that is still there is named, with its place", async () => {
  const t = show({ [PREVIEW]: preview(), [MOVE]: result({ kept_aside: [{ path: "figures/plot.png", now: "figures/.plot.png.old" }] }) });
  await t.start();
  await waitFor(() =>
    expect(notices()).toMatchObject([
      { details: ["The replaced figures/plot.png couldn't be put in the Recycle Bin or deleted. It is now figures/.plot.png.old."], persistent: true },
    ]),
  );
});

test.each([
  [refusal(404, "not_found", { path: "figures" }), "figures is no longer there. Nothing was moved."],
  [refusal(423, "file_locked", { path: "plot.png" }, "plot.png is locked by another program"), "plot.png is locked by another program. Check that no other program has it open and that you may change it, then try again. Nothing was moved."],
  [refusal(507, "disk_full"), "Not enough disk space. Free some space, then try again. Nothing was moved."],
  [
    refusal(409, "trash_unavailable", { path: "figures/plot.png" }),
    "plot.png can't be replaced, because this drive has no Recycle Bin to keep the old file in. Nothing was moved.",
  ],
  [refusal(422, "invalid_request", { errors: [] }), "Up to 1000 items can be moved at once. Nothing was moved."],
  [refusal(500, "file_operation_failed", null, "plot.png could not be moved or changed"), "plot.png could not be moved or changed. Nothing was moved."],
  [
    refusal(500, "file_operation_failed", null, "The files could not be moved. Nothing was changed."),
    "The files could not be moved. Nothing was changed.",
  ],
  [refusal(400, "path_outside_project", { name: "a:b" }, "Name contains forbidden characters"), "Name contains forbidden characters"],
  [refusal(400, "invalid_request", { path: "figures" }, "A folder cannot be moved into itself"), "A folder cannot be moved into itself"],
])("an error is told and the tree read again: %#", async (answer, text) => {
  const t = show({ [PREVIEW]: preview(), [MOVE]: answer });
  await t.start();
  await waitFor(() => expect(t.failed).toHaveBeenCalledWith(text));
  expect(t.reload).toHaveBeenCalled();
  expect(t.api.keys()).toEqual([PREVIEW, MOVE]);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("move_changed from the preview itself is told, not tried for ever", async () => {
  const t = show({ [PREVIEW]: refusal(409, "move_changed", null, "Something has changed since the preview") });
  await t.start();
  await waitFor(() => expect(t.failed).toHaveBeenCalled());
  expect(t.api.keys()).toEqual([PREVIEW]);
});

test("a second move waits for the user to try again while one is running", async () => {
  let answer!: (p: MovePreview) => void;
  const t = show({ [PREVIEW]: () => new Promise((r) => (answer = r)) });
  await t.start();
  await t.start();
  await waitFor(() => expect(t.failed).toHaveBeenCalledWith("Another move is still running. Try again when it is done."));
  expect(t.api.keys()).toEqual([PREVIEW]);
  await act(async () => answer(preview({ items: [] })));
});

const renamed = { from: "one.tex", to: "two.tex" };

test("rename: the same dialog, with its own title and buttons", async () => {
  const t = show({ [PREVIEW]: preview({ items: [renamed], edits: [edit], blocked: [block("unsaved", "main.tex", true)] }), [MOVE]: result({ moves: [renamed] }) }, "rename");
  await t.start();
  expect(await screen.findByRole("dialog", { name: "Rename one.tex" })).toHaveTextContent("Save main.tex first, then rename.");
  expect(button("Rename and update")).toBeDisabled();
  await t.press("Rename only");
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([renamed]));
  expect(t.sent(PREVIEW)).toEqual([{ items: [renamed], on_clash: {} }]);
  expect(notices()).toEqual([]);
});

test("rename: onto a taken name there is an error and no clash dialog", async () => {
  const t = show({ [PREVIEW]: preview({ items: [], clashes: [{ ...renamed, can_replace: true, why_not: null }] }) }, "rename");
  await t.start();
  await waitFor(() => expect(t.failed).toHaveBeenCalledWith("Target already exists"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

// ---- After the review ----------------------------------------------------------------------------

const two = [clash("a.png"), clash("b.png")];
const pause = (ms: number) => act(() => new Promise((r) => setTimeout(r, ms)));

test.each(["Escape", "Close", "Cancel"])("%s on a clash calls off the whole move", async (how) => {
  const t = show({ [PREVIEW]: preview({ clashes: two }), [MOVE]: result() }, "move", ["a.png", "b.png", "plot.png"]);
  await t.start();
  await screen.findByRole("dialog", { name: "a.png already exists" });
  if (how === "Escape") await t.user.keyboard("{Escape}");
  else await t.press(how);
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([]));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(t.api.keys()).toEqual([PREVIEW]);
});

test("a double click answers one clash, not the next one; a later click does", async () => {
  const t = show({ [PREVIEW]: inTurn(preview({ clashes: two }), preview()), [MOVE]: result() }, "move", ["a.png", "b.png"]);
  await t.start();
  await screen.findByRole("dialog", { name: "a.png already exists" });
  await pause(550);
  await t.user.click(screen.getByRole("button", { name: "Replace" }));
  await screen.findByRole("dialog", { name: "b.png already exists" });
  await t.user.click(screen.getByRole("button", { name: "Replace" }));
  await pause(0);
  expect(screen.getByRole("dialog", { name: "b.png already exists" })).toBeInTheDocument();
  await pause(550);
  await t.user.click(screen.getByRole("button", { name: "Skip" }));
  await waitFor(() => expect(t.sent(MOVE).map((b) => b.on_clash)).toEqual([{ "a.png": "replace", "b.png": "skip" }]));
});

test("nor does it answer the preview after a clash, or one shown again", async () => {
  const t = show({
    [PREVIEW]: inTurn(preview({ clashes: [clash("plot.png")] }), preview({ edits: [edit] })),
    [MOVE]: inTurn(refusal(409, "move_changed"), result()),
  });
  await t.start();
  await screen.findByRole("dialog", { name: "plot.png already exists" });
  await t.press("Keep both");
  await screen.findByRole("dialog", { name: "Move plot.png to figures/" });
  await t.user.click(screen.getByRole("button", { name: "Move only" }));
  await pause(0);
  expect(t.sent(MOVE)).toEqual([]);
  await pause(550);
  await t.user.click(screen.getByRole("button", { name: "Move only" }));
  await screen.findByText("Something changed since the preview. Check it again.");
  await t.user.click(screen.getByRole("button", { name: "Move only" }));
  await pause(0);
  expect(t.sent(MOVE)).toHaveLength(1);
  await pause(550);
  await t.user.click(screen.getByRole("button", { name: "Move only" }));
  await waitFor(() => expect(t.sent(MOVE)).toHaveLength(2));
});

test("a held Enter answers nothing, a new press does", async () => {
  const t = show({ [PREVIEW]: inTurn(preview({ clashes: [clash("plot.png")] }), preview({ edits: [edit] })) });
  await t.start();
  const skip = await screen.findByRole("button", { name: "Skip" });
  // The browser clicks a button on Enter unless the key press is stopped.
  expect(fireEvent.keyDown(skip, { key: "Enter", repeat: true })).toBe(false);
  expect(fireEvent.keyDown(skip, { key: "Enter" })).toBe(true);
  await t.press("Keep both");
  await screen.findByRole("dialog", { name: "Move plot.png to figures/" });
  expect(fireEvent.keyDown(screen.getByRole("button", { name: "Cancel" }), { key: "Enter", repeat: true })).toBe(false);
  await t.press("Cancel");
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([]));
});

const CHANGED = "The files changed. Check the selection and move again.";
const told = (emit: ReturnType<typeof fakeEvents>["emit"], from: string, to: string, project_id = "p1") =>
  act(() => emit("files.moved", { project_id, moves: [{ from, to }], edited: [] }));

test.each([
  ["the item", "plot.png", "old.png"],
  ["the item's name, taken by another", "b.png", "plot.png"],
  ["the target folder", "figures", "pictures"],
])("a move of %s closes the clash and the preview dialog and sends nothing", async (_, from, to) => {
  for (const asks of [preview({ clashes: [clash("plot.png")] }), preview({ edits: [edit] })]) {
    useNotices.setState({ items: [] });
    const { emit } = fakeEvents();
    const t = show({ [PREVIEW]: asks, [MOVE]: result() });
    await t.start();
    await screen.findByRole("dialog");
    told(emit, "other.png", "figures/other.png"); // these two change nothing
    told(emit, from, to, "p2");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    told(emit, from, to);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(t.done).toHaveBeenCalledWith(null));
    expect(notices().map((n) => n.text)).toEqual([CHANGED]);
    expect(t.api.keys()).toEqual([PREVIEW]);
    t.unmount();
    events.disconnect();
  }
});

test.each([
  ["above", "data/a", "data", "stuff"],
  ["inside", "data", "data/a.csv", "a.csv"],
])("so does a move of something %s the item", async (_, item, from, to) => {
  const { emit } = fakeEvents();
  const t = show({ [PREVIEW]: preview({ edits: [edit] }), [MOVE]: result() }, "move", [item]);
  await t.start();
  await screen.findByRole("dialog");
  told(emit, from, to);
  await waitFor(() => expect(t.done).toHaveBeenCalledWith(null));
  expect(t.sent(MOVE)).toEqual([]);
});

test("a move told of while a preview is fetched stops it too", async () => {
  const { emit } = fakeEvents();
  let answer!: (p: MovePreview) => void;
  const t = show({ [PREVIEW]: () => new Promise((r) => (answer = r)), [MOVE]: result() });
  await t.start();
  await waitFor(() => expect(t.api.keys()).toEqual([PREVIEW]));
  told(emit, "b.png", "plot.png");
  await act(async () => answer(preview()));
  await waitFor(() => expect(t.done).toHaveBeenCalledWith(null));
  expect(t.sent(MOVE)).toEqual([]);
  expect(notices().map((n) => n.text)).toEqual([CHANGED]);
});

test("another window's move during a request that is then refused stops the second try", async () => {
  const { emit } = fakeEvents();
  let answer!: (r: Response) => void;
  const t = show({ [PREVIEW]: preview(), [MOVE]: () => new Promise((r) => (answer = r)) });
  await t.start();
  await waitFor(() => expect(t.sent(MOVE)).toHaveLength(1));
  told(emit, "plot.png", "old.png");
  await act(async () => answer(refusal(409, "move_changed")));
  await waitFor(() => expect(t.done).toHaveBeenCalledWith(null));
  expect(t.api.keys()).toEqual([PREVIEW, MOVE]);
});

test.each(["before", "after"])("the event of the move itself doesn't count when it comes %s the answer", async (when) => {
  const { emit } = fakeEvents();
  const own = () => told(emit, "plot.png", "figures/plot.png");
  let answer!: (r: MoveResult) => void;
  const t = show({ [PREVIEW]: inTurn(preview(), preview({ edits: [edit] })), [MOVE]: () => new Promise((r) => (answer = r)) });
  await t.start();
  await waitFor(() => expect(t.sent(MOVE)).toHaveLength(1));
  if (when === "before") own();
  await act(async () => answer(result()));
  await waitFor(() => expect(t.done).toHaveBeenCalledWith([{ from: "plot.png", to: "figures/plot.png" }]));
  // The next move may be under way when it comes.
  await t.start();
  await screen.findByRole("dialog");
  if (when === "after") own();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  own(); // the same once more is another window's
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("rename: a move of the file closes the dialog", async () => {
  const { emit } = fakeEvents();
  const t = show({ [PREVIEW]: preview({ items: [renamed], edits: [edit] }) }, "rename");
  await t.start();
  await screen.findByRole("dialog");
  told(emit, "one.tex", "old.tex");
  await waitFor(() => expect(t.done).toHaveBeenCalledWith(null));
  expect(notices().map((n) => n.text)).toEqual(["The files changed. Check the selection and rename again."]);
});

test("the notice gives the new name of a file that got one", async () => {
  const kept = { from: "plot.png", to: "figures/plot (2).png" };
  const t = show({ [PREVIEW]: preview(), [MOVE]: inTurn(result({ moves: [kept] }), result({ moves: [kept, { from: "a.png", to: "figures/a.png" }] })) });
  await t.start();
  await waitFor(() => expect(notices().map((n) => n.text)).toEqual(["plot.png moved to figures/ as plot (2).png."]));
  await t.start();
  await waitFor(() => expect(notices()[1]?.text).toBe("2 items moved to figures/. New names: plot.png is now plot (2).png."));
});

test("a clash says where its item comes from when another has the same name", async () => {
  const t = show(
    { [PREVIEW]: preview({ clashes: [clash("a/plot.png"), clash("b/Plot.png"), clash("logo.pdf")] }) },
    "move",
    ["a/plot.png", "b/Plot.png", "logo.pdf"],
  );
  await t.start();
  expect(await screen.findByRole("dialog", { name: "plot.png already exists" })).toHaveTextContent("Item being moved: a/plot.png");
  await t.press("Skip");
  expect(await screen.findByRole("dialog", { name: "Plot.png already exists" })).toHaveTextContent("Item being moved: b/Plot.png");
  await t.press("Skip");
  expect(await screen.findByRole("dialog", { name: "logo.pdf already exists" })).not.toHaveTextContent("Item being moved");
});

test("a line that breaks for two reasons is listed once, with both", async () => {
  const line = { path: "main.tex", line: 7, text: "\\input{a}\\input{b}" };
  const t = show({ [PREVIEW]: preview({ unfixable: [{ ...line, reason: "First." }, { ...line, reason: "Second." }] }) });
  await t.start();
  const broken = await screen.findByRole("list", { name: "1 line will break and can't be updated:" });
  const entries = within(broken).getAllByRole("listitem");
  expect(entries).toHaveLength(1);
  expect(entries[0]).toHaveTextContent("First.");
  expect(entries[0]).toHaveTextContent("Second.");
});

test("a dialog that goes with the tree ends its move, and later moves say nothing about it", async () => {
  const { emit } = fakeEvents();
  const t = show({ [PREVIEW]: preview({ edits: [edit] }) });
  await t.start();
  await screen.findByRole("dialog");
  t.unmount();
  const closed = "The file list was closed before the move was made. Nothing was moved.";
  await waitFor(() => expect(notices().map((n) => n.text)).toEqual([closed]));
  told(emit, "plot.png", "old.png");
  await pause(0);
  expect(notices().map((n) => n.text)).toEqual([closed]);
  expect(t.api.keys()).toEqual([PREVIEW]);
});
