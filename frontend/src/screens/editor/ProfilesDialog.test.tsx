import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import type { ProjectOut } from "../../api/types";
import { useProjects } from "../../stores/projects";
import { mainFile, profile, project } from "../../test/fixtures";
import { mockApi } from "../../test/mockApi";
import { ProfilesDialog } from "./ProfilesDialog";

const final = profile({ id: "pf", name: "Final", engine: "xelatex", bib_mode: "always", resolved_engine: "xelatex" });
const draft = profile({ id: "pd", name: "Draft", bib_mode: "always", resolved_engine: "xelatex", job_name: "draft", timeout_s: 300 });
const thesis = (profiles = [final, draft]) => mainFile({ id: "r1", rel_path: "thesis.tex", profile_id: "pf", profiles });
const withMain = (m = thesis()): ProjectOut =>
  project({ default_root: "thesis.tex", roots: ["thesis.tex"], main_files: [m], selected: { root_id: "r1", profile_id: "pf" } });

const invalid = (field: string, message: string, arg?: string) =>
  new Response(JSON.stringify({ code: "invalid_setting", message, detail: { field, ...(arg ? { arg } : {}) } }), { status: 400 });

function show(routes: Record<string, unknown> = {}, p: ProjectOut = withMain()) {
  const api = mockApi({ "GET /projects/p1": p, ...routes });
  useProjects.setState({ projects: [p], current: "p1", loaded: true });
  const onClose = vi.fn();
  render(<ProfilesDialog projectId="p1" rootId="r1" onClose={onClose} />);
  const dialog = screen.getByRole("dialog", { name: "Profiles of thesis.tex" });
  return { api, onClose, dialog };
}

const field = (name: string) => screen.getByRole("textbox", { name });
const pick = (name: string) => screen.getByRole("combobox", { name });
const bodyOf = (api: ReturnType<typeof mockApi>, key: string) => api.calls.filter((c) => c.key === key).at(-1)?.body;

beforeEach(() => useProjects.setState({ projects: [], current: null }));
afterEach(() => vi.unstubAllGlobals());

test("profiles dialog: lists the profiles and shows the last-used one's settings", () => {
  const { dialog } = show();
  const list = within(dialog).getByRole("list", { name: "Profiles" });
  expect(within(list).getAllByRole("button").map((b) => b.textContent)).toEqual(["Final", "Draft"]);
  expect(within(list).getByRole("button", { name: "Final" })).toHaveAttribute("aria-current", "true");
  expect(field("Name")).toHaveValue("Final");
  expect(pick("Engine")).toHaveValue("xelatex");
  expect(within(pick("Engine")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Automatic",
    "pdfLaTeX",
    "XeLaTeX",
    "LuaLaTeX",
  ]);
  expect(pick("Bibliography")).toHaveValue("always");
  expect(within(pick("Bibliography")).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Automatic",
    "Always",
    "None",
  ]);
  expect(dialog).toHaveTextContent("The document picks BibTeX or Biber. Automatic runs it while every .bib file exists; Always runs it on every build.");
});

test("profiles dialog: choosing another profile shows its settings", async () => {
  const user = userEvent.setup();
  show();
  await user.click(screen.getByRole("button", { name: "Draft" }));
  expect(field("Name")).toHaveValue("Draft");
  expect(pick("Engine")).toHaveValue("auto");
  expect(field("Job name")).toHaveValue("draft");
  expect(screen.getByRole("spinbutton", { name: /Time limit/ })).toHaveValue(300);
  expect(screen.getByRole("spinbutton", { name: /Memory limit/ })).toHaveValue(null);
});

test("profiles dialog: Save sends every field; blank job name, timeout and memory send null", async () => {
  const user = userEvent.setup();
  const { api } = show({ "PATCH /profiles/pd": draft });
  await user.click(screen.getByRole("button", { name: "Draft" }));
  await user.clear(field("Job name"));
  await user.clear(screen.getByRole("spinbutton", { name: /Time limit/ }));
  await user.type(field("Extra arguments"), "-halt-on-error  -8bit");
  await user.selectOptions(pick("Bibliography"), "none");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(bodyOf(api, "PATCH /profiles/pd")).toEqual({
      name: "Draft",
      engine: "auto",
      bib_mode: "none",
      extra_args: ["-halt-on-error", "-8bit"],
      job_name: null,
      timeout_s: null,
      memory_mb: null,
    }),
  );
  await waitFor(() => expect(api.keys()).toContain("GET /projects/p1"));
});

test("profiles dialog: a field the server refuses shows its message under that field", async () => {
  const user = userEvent.setup();
  const shell = "Shell commands are set by the project's trust level.";
  const { api } = show({ "PATCH /profiles/pf": invalid("extra_args", shell, "-shell-escape") });
  await user.type(field("Extra arguments"), "-shell-escape");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(field("Extra arguments")).toHaveAccessibleDescription(expect.stringContaining(shell)));
  expect(field("Extra arguments")).toHaveAttribute("aria-invalid", "true");
  expect(field("Name")).not.toHaveAttribute("aria-invalid", "true");
  expect(api.keys()).not.toContain("GET /projects/p1");

  mockApi({ "PATCH /profiles/pf": invalid("job_name", "Another profile of this main file already uses that job name") });
  await user.clear(field("Extra arguments"));
  await user.type(field("Job name"), "draft");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(field("Job name")).toHaveAccessibleDescription(/already uses that job name/));
  expect(field("Extra arguments")).not.toHaveAttribute("aria-invalid", "true");
});

test("profiles dialog: a number out of range goes to the server, and its refusal shows under the field", async () => {
  const user = userEvent.setup();
  const { api } = show({ "PATCH /profiles/pf": invalid("memory_mb", "Must be a whole number from 1024 to 65536, or blank") });
  await user.type(screen.getByRole("spinbutton", { name: /Memory limit/ }), "5");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.getByRole("spinbutton", { name: /Memory limit/ })).toHaveAccessibleDescription(/whole number/));
  expect((bodyOf(api, "PATCH /profiles/pf") as { memory_mb: unknown }).memory_mb).toBe(5);
});

test("profiles dialog: New and Duplicate add a profile and show it", async () => {
  const user = userEvent.setup();
  const fresh = profile({ id: "pn", name: "New profile" });
  const copy = profile({ id: "pc", name: "Final copy", engine: "xelatex", bib_mode: "always", resolved_engine: "xelatex" });
  let current = withMain();
  const { api } = show({
    "POST /roots/r1/profiles": () => {
      current = withMain(thesis([final, draft, fresh]));
      return fresh;
    },
    "POST /profiles/pf/duplicate": () => {
      current = withMain(thesis([final, draft, fresh, copy]));
      return copy;
    },
    "GET /projects/p1": () => current,
  });
  await user.click(screen.getByRole("button", { name: "New" }));
  await waitFor(() => expect(field("Name")).toHaveValue("New profile"));
  expect(bodyOf(api, "POST /roots/r1/profiles")).toEqual({ name: "New profile" });

  await user.click(screen.getByRole("button", { name: "Final" }));
  await user.click(screen.getByRole("button", { name: "Duplicate" }));
  await waitFor(() => expect(field("Name")).toHaveValue("Final copy"));
  expect(screen.getByRole("button", { name: "Final copy" })).toHaveAttribute("aria-current", "true");
});

test("profiles dialog: New picks a name no profile has", async () => {
  const user = userEvent.setup();
  const taken = withMain(thesis([final, profile({ id: "pn", name: "New profile" })]));
  const { api } = show({ "POST /roots/r1/profiles": profile({ id: "p2", name: "New profile 2" }) }, taken);
  await user.click(screen.getByRole("button", { name: "New" }));
  await waitFor(() => expect(bodyOf(api, "POST /roots/r1/profiles")).toEqual({ name: "New profile 2" }));
});

test("profiles dialog: Rename puts the cursor in the name; Save renames", async () => {
  const user = userEvent.setup();
  const { api } = show({ "PATCH /profiles/pf": final });
  await user.click(screen.getByRole("button", { name: "Rename" }));
  expect(field("Name")).toHaveFocus();
  await user.keyboard("Camera-ready");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect((bodyOf(api, "PATCH /profiles/pf") as { name: string }).name).toBe("Camera-ready"));
});

test("profiles dialog: Delete removes the shown profile and is disabled for the last one", async () => {
  const user = userEvent.setup();
  let current = withMain();
  const { api } = show({
    "DELETE /profiles/pd": () => {
      current = withMain(thesis([final]));
      return undefined;
    },
    "GET /projects/p1": () => current,
  });
  await user.click(screen.getByRole("button", { name: "Draft" }));
  await user.click(screen.getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(api.keys()).toContain("DELETE /profiles/pd"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Draft" })).not.toBeInTheDocument());
  expect(field("Name")).toHaveValue("Final");
  expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Delete" })).toHaveAttribute("title", "A main file keeps at least one profile.");
});

test("profiles dialog: Remove from main files asks, then removes it and closes", async () => {
  const user = userEvent.setup();
  const { api, onClose } = show({ "DELETE /projects/p1/roots/r1": undefined });
  await user.click(screen.getByRole("button", { name: "Remove from main files" }));
  expect(api.keys()).not.toContain("DELETE /projects/p1/roots/r1");
  expect(screen.getByText(/thesis\.tex stays in the folder/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Remove thesis.tex" }));
  await waitFor(() => expect(api.keys()).toContain("DELETE /projects/p1/roots/r1"));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
});

test("profiles dialog: switching profile with unsaved edits asks first; Keep editing keeps them, Discard drops them", async () => {
  const user = userEvent.setup();
  show();
  await user.type(field("Job name"), "final");
  await user.click(screen.getByRole("button", { name: "Draft" }));
  expect(screen.getByText("Discard changes to Final?")).toBeInTheDocument();
  expect(field("Job name")).toHaveValue("final");

  await user.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(screen.queryByText("Discard changes to Final?")).not.toBeInTheDocument();
  expect(field("Name")).toHaveValue("Final");
  expect(field("Job name")).toHaveValue("final");

  await user.click(screen.getByRole("button", { name: "Draft" }));
  await user.click(screen.getByRole("button", { name: "Discard" }));
  expect(field("Name")).toHaveValue("Draft");
  expect(field("Job name")).toHaveValue("draft");

  // Without edits, no question.
  await user.click(screen.getByRole("button", { name: "Final" }));
  expect(screen.queryByText(/^Discard changes/)).not.toBeInTheDocument();
  expect(field("Name")).toHaveValue("Final");
});

test("profiles dialog: New, Duplicate and Delete with unsaved edits ask first", async () => {
  const user = userEvent.setup();
  const { api } = show({
    "POST /roots/r1/profiles": profile({ id: "pn", name: "New profile" }),
    "POST /profiles/pf/duplicate": profile({ id: "pc", name: "Final copy" }),
    "DELETE /profiles/pf": undefined,
  });
  await user.type(field("Extra arguments"), "-8bit");
  for (const action of ["New", "Duplicate", "Delete"]) {
    await user.click(screen.getByRole("button", { name: action }));
    expect(screen.getByText("Discard changes to Final?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep editing" }));
  }
  expect(api.keys().filter((k) => !k.startsWith("GET"))).toEqual([]);
  expect(field("Extra arguments")).toHaveValue("-8bit");

  await user.click(screen.getByRole("button", { name: "Duplicate" }));
  await user.click(screen.getByRole("button", { name: "Discard" }));
  await waitFor(() => expect(api.keys()).toContain("POST /profiles/pf/duplicate"));
});
