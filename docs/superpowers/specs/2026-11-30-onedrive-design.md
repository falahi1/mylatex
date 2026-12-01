# MyLaTeX: OneDrive-synced project folders (short design)

Date: 2026-11-30. Status: approach B chosen by the user; design approved by the user 2026-11-30.

## Why

On Windows 11, Documents and Desktop are often synced by OneDrive, so many people who install MyLaTeX will
open projects inside a OneDrive folder. A pre-publish check (agent-integration design, Part C) asked what
MyLaTeX does there.

## What the tests showed (2026-11-30, this laptop, OneDrive personal, Files On-Demand)

A throwaway folder in OneDrive, since sent to the Recycle Bin.

| Case | Result |
|---|---|
| Listing, the file tree, `is_symlink`/`is_junction` on a cloud-only file | A normal file with its real size; nothing downloaded [T] |
| Reading or building a cloud-only file, OneDrive running | Downloaded on first read (28 kB in 0.18 s); the pdfLaTeX build worked [T] |
| "Free up space" in a watched project | Fires `modified` events; the watcher reads the file, which downloads it again at once, so the space is never freed [T] |
| Reading a cloud-only file while the OneDrive app is closed | `OSError` errno 22 "Invalid argument" at once; not a `PermissionError`, so MyLaTeX shows no useful message [T] |
| 60 atomic saves of a 2 MB file while OneDrive uploads, and 60 plain writes | No error, no save over 0.2 s; the existing lock retry is enough [T] |
| Conflict copies | Not reproducible with one device. Microsoft names the copy after the computer (`main-PCNAME.tex`). A copy of the root holds `\documentclass`, so `detect_roots` finds two candidates and `choose_root` returns none for a project without a chosen root [code] |

A cloud-only file has `FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS` (0x400000) in `os.stat().st_file_attributes` [T].

## Goals

1. "Free up space" sticks while a project is open.
2. A file OneDrive cannot fetch gives a message that says so and what to do, when opening it and when
   building.
3. A OneDrive conflict copy next to a file is explained, can be compared with the original, and can be moved to
   the Recycle Bin; it never counts as a root candidate.

Non-goals: changing OneDrive settings (pinning, "Always keep on this device"); other sync clients (Dropbox,
Google Drive); conflict copies named after another computer; lock handling (no change needed).

Anti-goals: MyLaTeX downloading files the user didn't open or build; deleting a conflict copy without the user
asking (it goes to the Recycle Bin, never permanently).

## Approaches considered

- **A. Notice only:** a banner for projects in OneDrive. Cheap, but leaves both bugs. Not chosen.
- **B. Targeted fixes (chosen by the user):** the three goals above.
- **C. Pin projects on open:** changes the user's OneDrive settings unasked. Ruled out.

## Design

1. **Watcher.** `_handle` checks the attributes before reading. For a file with the recall attribute it
   publishes no hash and no `file.changed` for a modification (its content didn't change; only where it is
   stored did), but still counts adds and deletes for the tree. Open tabs are unaffected: their text is
   already in the editor.
2. **Cloud files that can't be fetched.** A read that fails with an `OSError` on a file with the recall
   attribute becomes a new `CloudFileUnavailable` error (code `cloud_file_unavailable`, 503): "chap.tex is
   only in OneDrive and couldn't be downloaded. Start OneDrive or check your connection, then try again."
   This covers opening a file and the other reads that go through `save.py`. Before a build, the existing
   preflight that reads the root file reports the same error for the root; for files the root `\input`s,
   the build's log is kept, and the build result adds the same sentence when a file it names is cloud-only
   [builder: find where the build turns a missing input into a problem, and add it there].
3. **Conflict copies.** A file named `<stem>-<COMPUTERNAME>.<ext>` or `<stem>-<COMPUTERNAME>-<n>.<ext>`, with
   `<stem>.<ext>` beside it, is a conflict copy (`COMPUTERNAME` from the environment, compared without regard to
   case). `detect_roots` skips such copies. The editor shows a notice in the existing banner area, one per
   copy: "OneDrive kept a conflicting copy of main.tex (main-PCNAME.tex)", with **Compare**, which opens the
   two side by side in the existing compare view, read-only, and **Move copy to Recycle Bin**, using the
   existing Recycle Bin path, which agent and user deletes already use. The copy stays in the file tree
   like any other file.

## Left to the builder

- Where exactly the notice lives and how it is dismissed (follow the existing banner patterns and the Plan 4
  interface rules).
- Whether Compare reuses `ConflictView` or the History compare.
- Tests: the attribute check is mocked in unit tests; one opt-in test marked like the Recycle Bin tests may
  use a real OneDrive folder, skipped when `%OneDrive%` is unset.

## My calls (not the user's)

- Only conflict copies named after this computer are recognised: a looser pattern (`<stem>-<anything>`)
  would catch ordinary names such as `chapter-1.tex`.
- No lock-retry change, on the test result.
- Error status 503 for an unreachable cloud file, matching `tex_not_found`.
