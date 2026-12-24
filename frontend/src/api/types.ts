/** Every event carries these (backend/studio/api/events.py). */
interface Envelope<T extends string> {
  type: T;
  ts: string;
  seq: number;
}

export type StudioEvent =
  | (Envelope<"build.queued"> & { build_id: string; project_id: string })
  | (Envelope<"build.started"> & { build_id: string; project_id: string; engine: string; root: string })
  | (Envelope<"build.pass"> & { build_id: string; tool: string; pass: number })
  | (Envelope<"build.output"> & { build_id: string; chunk: string })
  | (Envelope<"build.finished"> & {
      build_id: string;
      project_id: string;
      status: string;
      failure_code: string | null;
      error_count: number;
      warning_count: number;
      pdf_url: string | null;
      duration_ms: number;
    })
  | (Envelope<"file.changed"> & {
      project_id: string;
      path: string;
      hash: string | null;
      change: "added" | "modified" | "deleted";
    })
  /** The app moved files (routes_move.py); `edited`: those whose lines it changed, by their path after the move. */
  | (Envelope<"files.moved"> & { project_id: string; moves: MoveItem[]; edited: { path: string; hash: string }[] })
  | (Envelope<"file.tree_changed"> & { project_id: string })
  /** A ZIP is being unpacked (routes_import.py). The last one may stay below the total, which can be 0. */
  | (Envelope<"import.progress"> & { import_id: string; done_bytes: number; total_bytes: number })
  | (Envelope<"project.missing"> & { project_id: string })
  | (Envelope<"tex.status"> & {
      tools: Record<string, { path: string | null; version: string | null }>;
      package_db_ok: boolean | null;
      ready: boolean;
      auto_install: string;
      checked_at: string | null;
    })
  | (Envelope<"settings.changed"> & { project_id: string | null })
  | (Envelope<"projects.changed"> & {
      project_id: string;
      /** main_files: a main file, profile or the selection changed (routes_projects.py _main_files_changed). */
      kind: "renamed" | "duplicated" | "removed" | "deleted" | "relinked" | "updated" | "main_files";
    })
  // AI agents (backend/studio/agent/changes.py, live.py): requests name the windows asked; the asked windows answer.
  | (Envelope<"agent.connected"> & { project_id: string; session_id: string; label: string; colour: string })
  | (Envelope<"agent.edit_request"> & {
      request_id: string;
      window_ids: string[];
      project_id: string;
      path: string;
      old: string;
      new: string;
      change_id: string;
      label: string;
      colour: string;
      reason: string;
    })
  | (Envelope<"agent.undo_request"> & {
      request_id: string;
      window_ids: string[];
      project_id: string;
      path: string;
      change_id: string;
      before_text: string;
      after_text: string;
      occurrences: number;
      occurrence: number;
      create: boolean;
    })
  | (Envelope<"agent.flush_request"> & { request_id: string; window_ids: string[]; path: string })
  /** Before a move: which files have unsaved text in this window? Not an agent's, but asked and answered the same way. */
  | (Envelope<"agent.unsaved_request"> & { request_id: string; window_ids: string[]; project_id: string })
  | (Envelope<"agent.save_request"> & { request_id: string; window_ids: string[]; project_id: string; label: string })
  | (Envelope<"agent.change"> & {
      change_id: string;
      project_id: string;
      path: string;
      label: string;
      colour: string;
      reason: string;
      start_line: number;
      end_line: number;
    })
  | (Envelope<"agent.change_kept"> & { change_id: string; project_id: string; path: string })
  | (Envelope<"agent.change_undone"> & { change_id: string; project_id: string; path: string });

export type StudioEventType = StudioEvent["type"];
export type EventOf<T extends StudioEventType> = Extract<StudioEvent, { type: T }>;

/** Project-relative paths of one file or folder that moves. */
export interface MoveItem {
  from: string;
  to: string;
}

/** What a move does not look at, or can't tell. */
export interface MoveUnchecked {
  macro_paths: number;
  cloud_only: string[];
  unread: string[];
  moved_styles: string[];
  /** Other lines that name a moved file. */
  mentions: { path: string; line: number; text: string }[];
}

export interface MoveBlock {
  code: "unsaved" | "window_silent" | "agent_change" | "build" | "path_too_long" | "link" | "read_only";
  /** null for window_silent and build. */
  path: string | null;
  /** The move itself is possible, without the path updates. */
  only_updates: boolean;
}

/** backend/studio/api/routes_move.py PreviewOut (POST /projects/{id}/files/move/preview) */
export interface MovePreview {
  /** What will move: without skipped items and open clashes. */
  items: MoveItem[];
  clashes: (MoveItem & { can_replace: boolean; why_not: string | null })[];
  edits: { path: string; line: number; before: string; after: string }[];
  unfixable: { path: string; line: number; text: string; reason: string }[];
  unchecked: MoveUnchecked;
  blocked: MoveBlock[];
  token: string;
}

/** backend/studio/api/routes_move.py MoveOut (POST /projects/{id}/files/move) */
export interface MoveResult {
  moves: MoveItem[];
  /** By the path after the move. */
  edited: { path: string; hash: string }[];
  /** Replaced files that could not be removed, and where they are now. */
  kept_aside: { path: string; now: string }[];
  unchecked: MoveUnchecked;
}

export interface SettingValue {
  value: unknown;
  source: "default" | "global" | "project";
  warning?: string | null;
  /** Whether a project may set its own value (backend settings.py project_override). */
  project_override?: boolean;
}

/** backend/studio/api/app.py create_app notices */
export type AppNotice = { message: string } & (
  | { code: "database_restored" | "database_reset" | "backup_failed"; detail: null }
  | { code: "old_data_folder" | "old_output_folder"; detail: { path: string } }
  | { code: "unfinished_move"; detail: { moves: UnfinishedMove[] } }
);

/** backend/studio/files/movenote.py Unfinished: a move that a crash or power cut stopped */
export interface UnfinishedMove {
  project: string;
  /** Old and new path. */
  items: [string, string][];
  /** Where the files it replaces were to be set aside. */
  aside: string[];
}

export interface AppStatus {
  /** backend/studio/lifecycle.py read_previous_exit: "unclean" when the last run didn't shut down properly. */
  previous_exit: "clean" | "unclean" | "first_run";
  notices: AppNotice[];
  data_dir: string;
  /** pyproject.toml's version. */
  version?: string;
  /** Short hash of the served index.html; null when there is none. A different value means a newer interface. */
  ui_build?: string | null;
  /**
   * backend/studio/config.py build_root: why builds don't go to the app data folder's builds folder.
   * "not ascii" / "too long": the ProgramData fallback is used; "not yours" / "not available": there is no build folder.
   */
  build_root_reason?: "not ascii" | "too long" | "not yours" | "not available" | null;
}

/** backend/studio/api/routes_builds.py build_cache (GET /builds/cache); POST /builds/cache/clear answers { freed }. */
export interface BuildCache {
  bytes: number;
  folder: string;
  fallback_reason: AppStatus["build_root_reason"];
}

/** backend/studio/api/routes_files.py DraftCheckOut (POST /projects/{id}/drafts/check) */
export interface DraftCheck {
  path: string;
  action: "restore" | "drop" | "conflict" | "file_deleted" | "folder_missing";
  content: string;
  base_hash: string | null;
  disk_hash: string | null;
  encoding: string;
  eol: "lf" | "crlf";
  saved_at: string;
}

/** backend/studio/api/routes_projects.py ProjectOut */
export interface ProjectOut {
  id: string;
  path: string;
  name: string;
  output_slug: string;
  trust: string;
  default_root: string | null;
  pinned: boolean;
  created_at: string;
  last_opened_at: string;
  missing: boolean;
  /** The main files' paths. */
  roots: string[];
  main_files: MainFileOut[];
  /** The selected main file and its last profile; null when the project has no main file selected. */
  selected: { root_id: string; profile_id: string | null } | null;
}

/** backend/studio/api/routes_import.py ImportOut */
export interface ImportOut {
  project: ProjectOut;
  /** An example of a file name that may have been read wrongly. */
  guessed_name: string | null;
}

/** backend/studio/api/routes_projects.py ProfileOut: a build profile of one main file. */
export interface ProfileOut {
  id: string;
  name: string;
  /** "auto": the main file's % !TEX program comment, else compile.default_engine. */
  engine: "auto" | "pdflatex" | "xelatex" | "lualatex";
  bib_mode: "auto" | "always" | "none";
  extra_args: string[];
  /** null: the main file's name. */
  job_name: string | null;
  /** null: inherited from the settings. */
  timeout_s: number | null;
  memory_mb: number | null;
  /** The engine a build would use now (Automatic applied). */
  resolved_engine: string;
}

/** backend/studio/api/routes_projects.py MainFileOut */
export interface MainFileOut {
  id: string;
  rel_path: string;
  detected: string;
  /** The file is gone from the folder. */
  missing: boolean;
  /** The last-used profile. */
  profile_id: string | null;
  profiles: ProfileOut[];
}

/** backend/studio/tex/env.py TexStatus (as returned by GET /tex/status and the tex.status event) */
export interface TexStatus {
  tools: Record<string, { path: string | null; version: string | null }>;
  package_db_ok: boolean | null;
  ready: boolean;
  auto_install: string;
  /** ISO time the check finished (backend routes_builds.refresh_tex_status). */
  checked_at?: string | null;
}

/** The fields of backend BuildOut that the project list uses. */
export interface BuildSummary {
  status: string;
  created_at: string;
  finished_at: string | null;
}

/** backend/studio/files/drafts.py DraftSummary (GET /drafts) */
export interface DraftSummary {
  project_id: string;
  project_name: string;
  project_path: string;
  known: boolean;
  path: string;
  saved_at: string;
}

/** backend/studio/session.py */
export interface Layout {
  tree_px: number;
  tree_visible: boolean;
  /** 0 means 42 % of the width. */
  pdf_px: number;
  bottom_px: number;
  bottom_visible: boolean;
  bottom_user_set: boolean;
}

export interface TabState {
  path: string;
  line: number;
  column: number;
  scroll_top: number;
}

export interface WindowState {
  project_id: string;
  tabs: TabState[];
  active_tab: string | null;
  layout: Layout | null;
}

export interface Session {
  windows: WindowState[];
}

/** backend/studio/files/ops.py TreeNode (GET /projects/{id}/tree) */
export interface TreeNode {
  name: string;
  /** Project-relative, forward slashes; "" for the root. */
  path: string;
  kind: "file" | "dir" | "link";
  file_class: "source" | "asset" | "generated" | null;
  size: number | null;
  children: TreeNode[] | null;
  unreadable: boolean;
}

export interface TreeOut {
  root: TreeNode;
  truncated: boolean;
  /** OneDrive conflict copies: each `copy` sits beside its `original` (backend/studio/files/cloud.py). */
  conflict_copies: { copy: string; original: string }[];
}

/** backend/studio/analysis/deps.py DepsOut (GET /projects/{id}/analysis/dependencies) */
export interface DependenciesOut {
  /** Project-relative paths no main file uses; empty when the project has no main file. */
  unused: string[];
  /** Main files (project-relative) with no successful build recorded: their share of `unused` is estimated from source. */
  estimated_for: string[];
  last_builds: { root: string; profile_name: string; finished_at: string | null }[];
}

/** backend/studio/analysis/roots.py RootCandidate */
export interface RootCandidate {
  rel_path: string;
  score: number;
  reasons: string[];
}

/** backend/studio/api/routes_builds.py ProblemOut (GET /builds/{id}/problems) */
export interface Problem {
  severity: string;
  category: string;
  file: string | null;
  line: number | null;
  message: string;
  raw_excerpt: string;
  detail: Record<string, unknown> | null;
  /** backend studio/diagnostics/explain.py: one or two plain sentences, for the problems the catalogue knows. */
  explanation?: { id: string; text: string } | null;
  /** What the user can do about it in one click. */
  actions?: ProblemAction[];
}

/** backend studio/diagnostics/explain.py actions_for */
export type ProblemAction = { kind: "use_engine"; engine: "xelatex" | "lualatex" } | { kind: "allow_shell" };

/** backend/studio/api/routes_builds.py SyncBox: PDF points from the page's top-left, y the box's top. */
export interface SyncBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** backend/studio/api/routes_builds.py ForwardOut (source -> PDF) */
export interface ForwardOut {
  page: number;
  boxes: SyncBox[];
}

/** backend/studio/api/routes_builds.py ReverseOut (PDF -> source) */
export interface ReverseOut {
  file: string;
  line: number;
  in_project: boolean;
  kind: "project" | "generated" | "outside";
}
