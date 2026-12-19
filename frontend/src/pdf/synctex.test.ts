import { beforeEach, expect, test, vi } from "vitest";
import { ApiError, api } from "../api/client";
import { useProblemsUi } from "../problems";
import { useNotices } from "../screens/Notices";
import { useEditor } from "../stores/editor";
import { toPdf, toSource } from "./synctex";

const goTo = vi.fn(async () => {});
const texts = () => useNotices.getState().items.map((i) => i.text);
const answer = (over: object) => vi.spyOn(api, "post").mockResolvedValue({ file: "one.tex", line: 7, in_project: true, kind: "project", ...over });

beforeEach(() => {
  vi.restoreAllMocks();
  goTo.mockClear();
  useNotices.setState({ items: [] });
  useProblemsUi.setState({ files: ["main.tex", "one.tex"] });
  useEditor.setState({ goTo });
});

test("a project answer opens the file at the line with a flash", async () => {
  const post = answer({});
  await toSource("b1", 2, 10.5, 20);
  expect(post).toHaveBeenCalledWith("/builds/b1/synctex/reverse", { page: 2, x: 10.5, y: 20 });
  expect(goTo).toHaveBeenCalledWith("one.tex", 7, { flash: true });
  expect(texts()).toEqual([]);
});

test("an outside answer notifies 'This part of the PDF comes from article.cls, outside the project.'", async () => {
  answer({ file: "C:/MiKTeX/tex/latex/base/article.cls", in_project: false, kind: "outside" });
  await toSource("b1", 1, 0, 0);
  expect(texts()).toEqual(["This part of the PDF comes from article.cls, outside the project."]);
  expect(goTo).not.toHaveBeenCalled();
});

test("a .bbl answer notifies the bibliography wording; another generated file the plain one", async () => {
  answer({ file: "main.bbl", kind: "generated" });
  await toSource("b1", 1, 0, 0);
  answer({ file: "main.ind", kind: "generated" });
  await toSource("b1", 1, 0, 0);
  expect(texts()).toEqual([
    "This part of the PDF comes from main.bbl, which the build makes from your bibliography.",
    "This part of the PDF comes from main.ind, which the build makes.",
  ]);
  expect(goTo).not.toHaveBeenCalled();
});

test("a file no longer in the project notifies '{name} is no longer in the project.'", async () => {
  answer({ file: "two.tex" });
  await toSource("b1", 1, 0, 0);
  expect(texts()).toEqual(["two.tex is no longer in the project."]);
  expect(goTo).not.toHaveBeenCalled();
});

test("a project file is matched the way the problems list matches paths", async () => {
  useProblemsUi.setState({ files: ["Chapters/One.tex"] });
  answer({ file: "chapters\\one.tex" });
  await toSource("b1", 1, 0, 0);
  expect(goTo).toHaveBeenCalledWith("Chapters/One.tex", 7, { flash: true });
});

test("no_synctex notifies 'Compile again to jump between the source and the PDF.'", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(404, "no_synctex", "x"));
  await toSource("b1", 1, 0, 0);
  expect(texts()).toEqual(["Compile again to jump between the source and the PDF."]);
});

test("not_in_pdf notifies 'No source line for this spot.'", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(404, "not_in_pdf", "x"));
  await toSource("b1", 1, 0, 0);
  expect(texts()).toEqual(["No source line for this spot."]);
});

test("another failure is not swallowed", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(500, "boom", "x"));
  await expect(toSource("b1", 1, 0, 0)).rejects.toThrow();
});

test("two quick clicks: the older answer arriving last does not open its spot", async () => {
  let older: (v: unknown) => void = () => {};
  const post = vi.spyOn(api, "post");
  post.mockImplementationOnce(() => new Promise((res) => (older = res)));
  post.mockResolvedValueOnce({ file: "main.tex", line: 9, in_project: true, kind: "project" });
  const first = toSource("b1", 1, 0, 0);
  await toSource("b1", 1, 5, 5);
  older({ file: "one.tex", line: 7, in_project: true, kind: "project" });
  await first;
  expect(goTo).toHaveBeenCalledTimes(1);
  expect(goTo).toHaveBeenCalledWith("main.tex", 9, { flash: true });
});

const viewer = { showBoxes: vi.fn() };
const box = { page: 2, h: 1, v: 2, w: 3, height: 4 };

test("toPdf shows the boxes on the page the route gives", async () => {
  viewer.showBoxes.mockClear();
  const post = vi.spyOn(api, "post").mockResolvedValue({ page: 2, boxes: [box] });
  await toPdf("b1", "one.tex", 7, viewer as never);
  expect(post).toHaveBeenCalledWith("/builds/b1/synctex/forward", { file: "one.tex", line: 7 });
  expect(viewer.showBoxes).toHaveBeenCalledWith(2, [box]);
});

test("not_in_pdf notifies 'This line isn't in the PDF.'", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(404, "not_in_pdf", "x"));
  await toPdf("b1", "one.tex", 7, viewer as never);
  expect(texts()).toEqual(["This line isn't in the PDF."]);
});

test("forward no_synctex notifies the Compile again wording", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(404, "no_synctex", "x"));
  await toPdf("b1", "one.tex", 7, viewer as never);
  expect(texts()).toEqual(["Compile again to jump between the source and the PDF."]);
});

test("another forward failure is not swallowed", async () => {
  vi.spyOn(api, "post").mockRejectedValue(new ApiError(500, "boom", "x"));
  await expect(toPdf("b1", "one.tex", 7, viewer as never)).rejects.toThrow();
});

test("two forward requests: the older answer arriving last does not draw; a reverse request does not cancel a forward one", async () => {
  viewer.showBoxes.mockClear();
  let older: (v: unknown) => void = () => {};
  const post = vi.spyOn(api, "post");
  post.mockImplementationOnce(() => new Promise((res) => (older = res)));
  post.mockResolvedValueOnce({ page: 3, boxes: [] });
  const first = toPdf("b1", "one.tex", 7, viewer as never);
  await toPdf("b1", "one.tex", 8, viewer as never);
  older({ page: 1, boxes: [] });
  await first;
  expect(viewer.showBoxes).toHaveBeenCalledTimes(1);
  expect(viewer.showBoxes).toHaveBeenCalledWith(3, []);

  let slow: (v: unknown) => void = () => {};
  post.mockImplementationOnce(() => new Promise((res) => (slow = res)));
  post.mockResolvedValueOnce({ file: "one.tex", line: 7, in_project: true, kind: "project" });
  const forward = toPdf("b1", "one.tex", 9, viewer as never);
  await toSource("b1", 1, 0, 0);
  slow({ page: 4, boxes: [] });
  await forward;
  expect(viewer.showBoxes).toHaveBeenLastCalledWith(4, []);
});
