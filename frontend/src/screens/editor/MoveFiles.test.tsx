import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import type { MoveBlock, MoveItem, MovePreview, MoveResult, MoveUnchecked } from "../../api/types";
import { mockApi } from "../../test/mockApi";
import { useNotices } from "../Notices";
import { useMoveFiles } from "./MoveFiles";

beforeEach(() => useNotices.setState({ items: [] }));
afterEach(() => vi.unstubAllGlobals());

const PREVIEW = "POST /projects/p1/files/move/preview";
const MOVE = "POST /projects/p1/files/move";
const nothing: MoveUnchecked = { macro_paths: 0, cloud_only: [], unread: [], moved_styles: [] };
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

/** The hook with one button that starts `act`. */
function show(routes: Record<string, unknown>, act: "move" | "rename" = "move", paths = ["plot.png"], folder = "figures") {
  const api = mockApi(routes);
  const reload = vi.fn(async () => {});
  const done = vi.fn<(moved: MoveItem[]) => void>();
  const failed = vi.fn<(message: string) => void>();
  function Harness() {
    const moves = useMoveFiles("p1", reload);
    const start = () => (act === "move" ? moves.move(paths, folder) : moves.rename("one.tex", "two.tex"));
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
    press: (name: string) => user.click(screen.getByRole("button", { name })),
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
  unchecked: { macro_paths: 2, cloud_only: ["old.tex"], unread: ["locked.tex"], moved_styles: ["my.sty"] },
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
  for (const name of ["old.tex", "locked.tex", "my.sty"]) expect(dialog).toHaveTextContent(name);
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
  await t.user.click(within(dialog).getAllByRole("button", { name: "Close" })[1]);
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
          "Lines that load these moved files aren't checked: my.sty.",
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
  [refusal(423, "file_locked", { path: "plot.png" }, "plot.png is locked by another program"), "plot.png is locked by another program. Close it there, then try again. Nothing was moved."],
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
  const t = show({ [PREVIEW]: () => new Promise(() => {}) });
  await t.start();
  await t.start();
  await waitFor(() => expect(t.failed).toHaveBeenCalledWith("Another move is still running. Try again when it is done."));
  expect(t.api.keys()).toEqual([PREVIEW]);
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
