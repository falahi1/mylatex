# Plan 6b: the two items parked by Plan 6a

Date 2026-12-12. Status: draft for the user's review.

Plan 6b itself (browser journeys, window sizes, kill tests, the CI job) is designed in `2026-12-11-plan-6-release-checks-design.md`, section 7.2 and the "Window" row of section 5, and is not reopened here. This document covers only the two items Plan 6a parked (Plan 6a ledger, "Parked for the user").

## 1. Project rename retries a held folder

### Why

`rename_project` (`backend/studio/projects/registry.py`) renames the output folder, then the project folder, then the registry row, undoing the earlier steps when a later one fails. Antivirus or the Windows indexer can hold a just-created folder for a moment, so a rename right after a create can fail with `PermissionError` although nothing is really in use. It was never reproduced, but `test_rename_reverts_output_when_folder_locked` once failed with `output_locked`: the *output* folder, which that test does not lock, was held. That fits the explanation. `test_rename_case_only` and that test are quarantined with the `unreliable` marker.

### Goals

- A rename that meets a brief hold succeeds for the user.
- A folder that is really in use still fails with today's error, after a short, bounded wait.
- Both quarantined tests return to the gate if they prove reliable.

### Non-goals and anti-goals

- No retry on errors other than `PermissionError`: a missing folder or a name clash fails at once, as now.
- No unbounded or long wait: the interface must not hang on a folder that is really open.

### Approaches

| Approach | Gain | Cost |
|---|---|---|
| **A. Bounded retry on `PermissionError` (chosen)** | Small, local, covers brief holds | A real lock now fails about 1.5 s later |
| B. Keep the tests quarantined, no app change | No code | Real users still hit the failure; the gate stays blind to rename bugs |
| C. Detect the holder (Restart Manager) and wait for it | Precise | Much more code for a suspected, unreproduced cause |

### Design

- One helper retries a rename on `PermissionError` with waits of 50, 100, 200, 400 and 750 ms (about 1.5 s in all), then raises the last error. Used for the output-folder rename, the project-folder rename and both undo renames in `rename_project`. Errors map to `output_locked` and `folder_locked` exactly as today.
- New test: a helper holds the new project folder open (a handle without share-delete) and releases it after 300 ms on a timer; the rename succeeds. A second test holds it past the budget and gets `folder_locked`, with the output folder put back.
- `test_rename_reverts_output_when_folder_locked` keeps its meaning and runs about 1.5 s longer.
- **Un-quarantine rule:** in PowerShell on this laptop, each of the two tests 200 times on its own and `tests/backend/test_project_ops.py` 30 times whole. No failure: the `unreliable` marker comes off both, and they run in the cloud gate. Any failure: the marker stays and the result goes in the ledger.

## 2. Building non-ANSI-named projects on drives without 8.3 names

### Why

latexmk runs under Perl, which reads its working folder through the ANSI code page. A folder whose name falls outside it (for example Japanese on a Western Windows) is reachable only through its 8.3 short name, and drives other than C: often have none (second drives, USB sticks; on GitHub's runners D: has none). Today `unreachable_by_perl` (`backend/studio/build/command.py`) catches this and the build stops with `path_not_reachable` and advice to rename or move the folder.

Only Perl's side needs an ASCII path: the build output already goes to an ASCII build folder, and the Python side handles Unicode paths. latexmk's working folder and, for a root in a subfolder, `TEXINPUTS` are the only places the project path reaches Perl.

### Goals

- Such a project builds like any other, with no action from the user.
- Problems point at the project's own files, as for any other build.

### Non-goals and anti-goals

- **Anything that could change or delete project files through the link.** The link is a door into the user's project; no cleanup may ever go through it.
- A link that lingers, or that points anywhere but the project being built.
- Changing builds that work today: the link is used only when today's check fires.
- Network shares: a junction cannot point at one, so they keep today's message.

### Approaches

| Approach | Gain | Cost |
|---|---|---|
| **A. Directory junction with an ASCII name (chosen)** | No admin rights; a folder of the app's own, not visible in Explorer's drive list | Must be made, checked and removed safely |
| B. `subst` drive letter | Simple command | Takes a drive letter for the whole sign-in session, shows in Explorer, can collide with other drives, and a crash leaves a stray drive |
| C. Create an 8.3 short name (`fsutil`) | Uses the existing path | Needs admin rights; changes the user's drive |
| D. Copy the project to an ASCII folder and build the copy | No link | Slow for large projects; problems and file times point at the copy |

**Lifetime (user decision 2026-12-12): one build.** The link is made before the build and removed after it. The user does not use inverse search from an external reader, which is the one thing a longer-lived link would keep working (SyncTeX records the link path).

### Design

- **Where:** a `links` folder beside `builds`, chosen by the same rule as the build root: in the app-data folder when that path is ASCII and short enough, else under the owner-only ProgramData fallback. It is not inside `builds`, so the size-limited build cleanup never sees it. One link per build, named by the project id (`links\<project id>`), pointing at the project folder.
- **When:** only when `unreachable_by_perl` reports the folder. The build command is then made with the link in place of the project root, so latexmk's working folder and `TEXINPUTS` are ASCII. The output folder is unchanged.
- **Checks before the build starts:**
  - `links` is a real folder of this user's (not itself a link), as the ProgramData fallback rule already requires of `builds`.
  - A leftover entry with the same name is removed first (as a link, never entered).
  - After creating the link, its target is read back and must be exactly the project folder; otherwise the build fails with an infrastructure error and the link is removed.
- **Removal:** after the build on every exit path (success, failure, cancel, crash of the worker), and at start-up every leftover entry in `links` that is a junction is removed. Removal deletes the link itself (`os.rmdir` on the junction), never its contents. An entry in `links` that is not a junction is left alone and logged.
- **Cleanup safety:** every recursive delete in app data (the build cleanup, `forget_project`, drafts, history, previews) must not descend into a junction. A test puts a canary file in a link's target and runs each of these paths; the canary must survive.
- **Problems and log:** a problem whose file path starts with the link path is rewritten to the project path, so it opens the right file in the editor. Most problems already use relative names (`./main.tex`). The raw log is shown as latexmk wrote it.
- **When a link can't be made** (for example a network share, or a filesystem that refuses), the build stops with today's `path_not_reachable` message.

### Assumptions to verify first

- [A] A junction on C: can point at a folder on a FAT32 or exFAT drive, and Perl and the engines work through it. If not, those drives keep today's message.
- [A] latexmk, the three engines, BibTeX and Biber all build through the junction on a drive without 8.3 names: proved in the cloud, where D: has none, with a Japanese-named project.
- [A] Python's `shutil.rmtree` in 3.13 and 3.14 does not follow a junction; if any path relies on it, it is checked by the canary test.

## 3. Left to the builder

- Where the retry helper lives and how its waits are made testable without slowing the suite.
- How the junction is created (`_winapi.CreateJunction` or `mklink /J`) and read back.
- Which test files hold the new tests, and whether the cloud test of item 2 joins an existing smoke job or the full suite.
