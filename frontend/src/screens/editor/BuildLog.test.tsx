import { afterEach, expect, test } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { useBuild } from "../../stores/build";
import { BuildLog } from "./BuildLog";

afterEach(() => useBuild.getState().leave());
const set = (s: Partial<ReturnType<typeof useBuild.getState>>) => act(() => useBuild.setState(s));

test("build log: says so when nothing has been built", () => {
  render(<BuildLog rootName="report.tex" />);
  expect(screen.getByText("No builds yet. Press Ctrl+Enter to compile report.tex.")).toBeInTheDocument();
});

test("build log: streams output and shows the stored log after the build", () => {
  render(<BuildLog rootName="report.tex" />);
  set({ state: "building", buildId: "b1", log: "" });
  expect(screen.getByText("Waiting for output…")).toBeInTheDocument();
  set({ log: "This is pdfTeX\n(./main.tex" });
  const log = screen.getByLabelText("Build log");
  expect(log).toHaveTextContent("This is pdfTeX");
  expect(log).toHaveAttribute("aria-busy", "true");
  set({ log: "This is pdfTeX\n(./main.tex\nOutput written." });
  expect(log).toHaveTextContent("Output written.");
  // The stored log replaces the stream when the build ends.
  set({ state: "built", log: "stored log of b1" });
  expect(log).toHaveTextContent("stored log of b1");
  expect(log).toHaveAttribute("aria-busy", "false");
  set({ log: "" });
  expect(screen.getByText("No log for this build.")).toBeInTheDocument();
});
