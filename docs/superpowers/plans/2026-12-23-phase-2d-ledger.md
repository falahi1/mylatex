# Phase 2d ledger: files

Plan: `docs/superpowers/plans/2026-12-23-phase-2d-files.md`. Design: `docs/superpowers/specs/2026-12-23-phase-2d-files-design.md`.
Branch `worktree-phase-2d-files`, base `3f8ec25`.

Phase 2d adds two things. One or many files are moved in the file tree, by drag or with **Move to…** from the keyboard; the lines that name them are shown first and updated on the user's yes, and everything the app keeps about a file (open tabs in every window, history, drafts, pending agent changes, main file and profiles) follows it. Rename works the same way. **Import ZIP…** on the project list checks a ZIP before any of its content is written and opens it as a new Restricted project; a ZIP that breaks a rule is refused as a whole.

Status: merged to local `main` on 2026-12-23 (fast-forward to `b8f14b6`), not pushed or released; on `main` the frontend suite (823 passed), the build and the fast set (3036 passed, 2 skipped) were run again. 11 tasks; Tasks 1 to 10 each ended with a clean review (fix rounds: four for Task 1, one each for Tasks 2 to 7 and 10, none for Tasks 8 and 9). Task 11's review was clean too, with seven minor findings. The whole-branch review of `3f8ec25..15d1335` said "ready with fixes": nothing critical, three important and seven minor findings, and no way found to lose the user's work (249 moves with 288 saves at the same time; the app killed at two points of a move). One fix wave followed (below); its re-review said "ready to merge", with minor findings only. Counts on the final code: frontend 823 passed (61 files, 2 min 3 s), build clean; `test_journeys.py` in the browser 16 passed, 1 deselected (J3) in 3 min 37 s; `-m tex tests/backend/test_move_real.py` 18 passed (2 min 50 s); fast set 3036 passed, 2 skipped (657 + 605 + 685 + 1089 in four parallel parts, about 5 min); no failure and nothing run twice. The whole browser set (58 passed, J3 deselected, 14 min 34 s) and `-m tex` for `test_build_integration.py` and `test_move_real.py` (98 passed, 11 min 32 s) were run again on the final code. Counts on the tree of Task 11: frontend 819 passed (61 files, 2 min 4 s), build clean; browser 58 passed, 1 deselected (the opt-in J3) in 14 min 20 s (typing lost when killed: browser 4.7 s, both 4.7 s, backend 0.0 s, limit 6.0 s); `-m tex tests/backend/test_move_real.py tests/backend/test_build_integration.py` 98 passed (11 min 52 s); fast set 2922 passed, 2 skipped (867 + 627 + 585 + 843 in four parallel parts, 6 min 17 s).

## Open decisions for the user

1. **A move cut short by a crash or power cut** (Ruling 29). Decided 2026-12-24: a notice, no recovery. While a move runs, `<data>/moves/<id>.json` (`backend/studio/files/movenote.py`) holds the project's name, the old and new paths and where replaced files are set aside; the next start names them in a banner until it is dismissed. Nothing is put back by itself, and the notice doesn't say which files had already moved. A crash in the moment between the end of a move and the removal of its note gives a notice about a move that had finished, hence "may be half done". A note that can't be written doesn't stop the move. Tests: `test_move_note.py` kills a real move; a browser test in `ui/test_kill.py` shows and dismisses the notice.
2. **A cut-off PDF passed as this build's PDF.** Fixed 2026-12-24. A build that writes no PDF was already a failure; here `xdvipdfmx`, stopped by an image it can't include (exit 12), had left the first 186 bytes of one, so the build was "succeeded with warnings". When latexmk exits with an error, a PDF without `%%EOF` in its last 1024 bytes no longer counts, and the build fails with the console output as the reason. A PDF is not judged after a clean exit.
3. **A second name for a folder got past the location checks.** Fixed 2026-12-24. Device paths (`\\?\C:\…`, `\\.\C:\…`) are refused as a project location, as an import location and as the Build folder; a stored Build folder of that form counts as invalid. Folders on different roots are now compared by identity as well, so `\\localhost\C$\…` can no longer open the app's own data or a registered folder a second time; other shares work as before. Not covered: a drive or server that reports no file identity.
4. **The real OneDrive test** (`test_moving_a_cloud_only_file_keeps_it_cloud_only`): run on 2026-12-24 with the user's approval, passed, as did the older one (2 passed in 23 s). `scripts/release_check.py` runs both in its "OneDrive test" part when OneDrive is running.

## Assumptions

- ZIP limits: 2 GiB unpacked in total, a compression ratio of 200:1 for a file over 10 MiB, 100 MiB of free space beyond the unpacked total. Chosen, not measured on real projects.
- The `subfiles` package isn't installed here. What the app does with `\documentclass[../main]{subfiles}` (it counts as an unchecked path) comes from knowledge of the package, not from a build.
- Moving a cloud-only file doesn't download it. Section 3.4 of the design promises this; the test in decision 4 showed it on 2026-12-24, without a running app's file watcher.
- 259 characters is applied to every moved or unpacked path, even where Windows allows longer ones, since not every TeX tool does.

## Not tested

- ZIPs made on macOS, by Overleaf, by Explorer and from a OneDrive folder. (Archives from 7-Zip, tar, zip.exe and PowerShell's Compress-Archive were accepted in Task 8's review.) A ZIP made from a OneDrive folder is the likeliest to fail: OneDrive's files can carry an attribute that the check refuses as a link.
- FAT, exFAT and network drives, for moving and for importing.
- Screen readers. Roles, names and announcements are tested, but none was listened to.
- A drag made with a real mouse, and files dragged in from Explorer: the browser tests drag through Edge's debugging interface, which uses the browser's real drag events but not Windows' own drag.
- To try by hand: Cancel while a ZIP is still uploading; a ZIP with two main files, which asks for one; the ZIP deleted after it was chosen; two files that swap names in Explorer while the Delete dialog is open.

## What was built

- Task 1: `backend/studio/analysis/refs.py`, pure: finds every name in `\input`, `\include`, `\includeonly`, `\subfile`, `\includegraphics`, `\graphicspath`, `\bibliography`, `\addbibresource`, `\bibliographystyle` and `% !TEX root` with its position, and works out which of them a move breaks and their new text. A new name is offered only if it is looked up again and finds exactly the moved file, for every main file that uses the line; otherwise the line is listed with a reason. What can't be read (macro-built names, `\import`, `\lstinputlisting` and others) is counted and mentioned.
- Task 2: `plan_move` in `backend/studio/files/move.py`: what a move would do, without changing anything. Clashes with the choices left (Replace, Keep both, Skip), what blocks the move or only the path updates, and a token that stands for the plan and the hash of each file to be edited or replaced.
- Task 3: `apply_move`: History entries, renames, path edits, one database transaction, drafts and stored tabs, with the reverse of each step registered before it. A failure at any step puts back names, bytes, rows and drafts; if that fails too, `MoveIncomplete` says where each file was last seen. Replaced text goes to History, anything else to the Recycle Bin.
- Task 4: `POST /projects/{id}/files/move/preview` and `/files/move`. Every open window is asked for its unsaved paths first; one that doesn't answer refuses the move. `/file/rename` is a move of one item now, so a renamed file keeps its history and pending agent changes. `ops.rename_entry` is gone.
- Task 5: the `files.moved` event. In every window open tabs, tabs closed with unsaved edits, drafts, agent marks and the problems of finished builds follow. Tabs have an id of their own, so cursor, scroll position and Ctrl+Z survive a move.
- Task 6: several items can be selected in the tree (Ctrl+click, Shift+click, Shift and Ctrl with the arrow keys, Ctrl+Space, Ctrl+A), and Delete, Copy path and Move to… act on all of them. The Delete dialog closes with a notice if its files change.
- Task 7: `MoveFiles.tsx`: dragging, the drop label, Move to…, the clash and preview dialogs, F2. A clash dialog's Cancel, Esc and X call off the whole move. A dialog ignores the mouse for its first 500 ms and a held Enter altogether, so that a double click or a held key answers one question only.
- Task 8: `backend/studio/projects/zipcheck.py`: every rule of the design's section 3.6, from the ZIP's index alone, on names as they are stored. 209 tests with ZIPs made by the test code.
- Task 9: `backend/studio/projects/importzip.py` and `routes_import.py`: unpacks into `.mylatex-import-<8 hex>` beside the destination while counting real bytes, then renames it into place and registers the project as Restricted. A note in app data lets the next start delete what a crash left.
- Task 10: the Import ZIP dialog: name, location, progress (Uploading, Checking the ZIP, Unpacking), Cancel until the import is complete, a sentence for each refusal with up to 10 names, the question for a ZIP without `.tex`, and the main-file question shared with Open folder.
- Task 11: journeys J9 and J10 with seven short tests beside them, a kill test, the window sizes of the new dialogs, the OneDrive test (not run), the status and this ledger.

## Rulings

Made by the controller, with the cost if wrong:

1. The move route plans again and refuses on any block that applies, whatever the token says. Cost: none.
2. `check_zip` takes `free_bytes`; None skips the disk check. Cost: one parameter.
3. After a failed move the state is exactly as before, its History rows included. Cost: none.
4. Test suites run in parallel parts with their own `--basetemp`. Cost: timing tests can fail under load; those are run again alone.
5. Quoted or braced names are counted as unchecked paths, not updated. Cost: the sentence speaks of macros.
6. `\graphicspath` in the project's `.sty` and `.cls` files counts for looking images up. Cost: a style no main file loads could add a folder; the second lookup still guards the new text.
7. `./` and `../` names are looked up from the main file's folder only; `\include` and `\bibliography` only as `.tex` and `.bib`; the new text shown for a line holds all of its edits.
8. `\includeonly` is a reference, written with the same text as its `\include`. Without it a chapter disappears with no error (seen in a real build). The design was amended.
9. Images are looked up one extension at a time over all folders, as graphicx does (seen in a real build). The design was amended.
10. A known command whose argument can't be read is counted, `\input` without braces included.
11. An `\includeonly` whose matching `\include` would get other text is listed, not edited. Cost: one manual edit in a rare layout.
12. A plain alias (`\let\inp\input`) is not counted, as `\let\oldinput\input` is common and harmless. Cost: a path used through such an alias breaks unreported.
13. An `\includeonly` is compared with its main file's own `\include`s if everything that main file loads can be read, otherwise with every one of that name in the project. Cost: now and then a "can't be updated" line that wasn't needed.
14. `\import`, `\subimport` and their family and `\InputIfFileExists` are counted, and make a main file "not fully readable". Cost: a note in projects that use them.
15. `\lstinputlisting`, `\includepdf`, `\includesvg`, `\verbatiminput` and `\inputminted` are counted too. Cost: the same.
16. Task 1's fourth round went to the same implementer. Cost: none.
17. `\@input` and `\subfileinclude` are counted as well. Cost: none.
18. `\documentclass[../main]{subfiles}` counts as unchecked. Cost: projects with that class always get the note.
19. A cloud-only file can't be replaced (hashing it would download it); a read-only file whose lines would change blocks only the updates. Cost: none.
20. `.tex` files that could not be read are named in the preview (`unchecked.unread`). Cost: one more field.
21. Keep both numbers a folder after its whole name (`v1.2` becomes `v1.2 (2)`). Cost: none.
22. A folder that holds a link can't be moved, and the link is named. Cost: the user moves the rest by hand.
23. Only the project's own main files can't be replaced; one that is merely detected can, and its text goes to History. Cost: small, can be undone.
24. A path that is too long but gets no longer passes. Cost: none.
25. `\input` finds `name.tex` in any folder before a bare `name` (seen in real builds). `static_inputs` keeps its old order, which only affects the unused marks. Cost: none.
26. Replace isn't offered for a file that is not text on a drive without a Recycle Bin. Cost: one check for each clash.
27. Mixed line endings are kept line by line; a main file moved onto the path of a missing, selected main file becomes the selected one. Cost: none.
28. All minor findings of Task 3's review were fixed at once, as the code moves users' files. Cost: a larger round.
29. No recovery after a kill in the middle of a move (decision 1 above).
30. `move.py` stays one file for now; the whole-branch review decides about splitting it. Cost: a longer file to read.
31. `/file/rename` doesn't ask the windows for unsaved paths; the interface renames through `/files/move`, which does. Cost: a direct API call gets no such check, as before.
32. No claim rests on the loaded run of Task 3 (below). Cost: none.
33. `/file/rename` now refuses during a build, for links, paths over 259 characters and a leftover draft at the new name; a request holds at most 1000 items. Cost: a rename waits for the build.
34. `ops.rename_entry` was removed with its tests. Cost: none.
35. Replaced by Ruling 36.
36. Tabs have an id that follows them, and the editor keeps its states by it. Cost: a change in `CodeEditor.tsx`, which the plan did not list.
37. A file created again at its old place while it is being moved stays, with a notice; the moved tab keeps its text. Cost: a stray file the user removes.
38. The Delete dialog closes with a notice if what it is about changes. Cost: Delete is pressed again.
39. A delete that fails in part says what went, and an item hidden by then doesn't come back into the selection. Cost: none.
40. The tree is read again on `files.moved`, and Delete, Move to…, F2 and a drop wait for that. Cost: a few hundred ms in a rare moment.
41. Cancel in a move's clash dialog calls off the whole move; uploads stay as they were. Cost: one more button.
42. A move that touches an item or the target folder closes an open clash dialog, preview or name field, and nothing is sent. Cost: the user starts again.
43. All six minor findings of Task 7's review were fixed or recorded. Cost: none.
44. `x:stream` counts as a path that leads outside, `a.tex:stream` as a bad name. Cost: none, both are refused.
45. ZIP details: an index that is too large is `too_large`; bytes before the first entry are refused only if offsets are wrong; `COM¹` to `COM³`, `LPT¹` to `LPT³`, `CONIN$` and `CONOUT$` are refused as names.
46. A name over 771 characters may be reported as too long before the other path rules. Cost: a less apt message.
47. Folders in a ZIP are limited to 247 characters, files to 259: Windows without long paths can't create longer ones, and a ZIP must be refused before it is unpacked. Cost: a very deep folder is refused on a PC that could take it.
48. The dialog's Cancel drops the connection as well as calling the cancel route. Cost: none.
49. The four minor findings of Task 10's review were fixed at once, as they decide whether the dialog tells the truth after a late cancel. Cost: one short round.
50. A line that names a moved file outside the known commands is mentioned with file and line, not called broken and not edited, as a name in running text may be no reference at all. The design was amended. Cost: now and then a mention that wasn't needed.
51. Paths in `refs.py` are compared as Windows does (`os.path.normcase`), as in `move.py`, not with `casefold`, which takes `straße` and `strasse` for one name. Cost: none.
52. Text in `verbatim`, `lstlisting`, `minted`, `\verb` and the like is skipped, for edits and for mentions: an example isn't a reference. The design was amended. Cost: in rare layouts a real reference is hidden too (see the fix wave's minors).
53. The minor findings of the whole-branch review and of Task 11's review went into the one fix wave, except that builds wait while a move is being planned, which stays. Cost: a larger wave.
54. `move.py` isn't split now, which settles Ruling 30. Decisions 1 and 3 are the user's: the first is outside the design, the second older than this phase.

## The fix wave after the whole-branch review

- A moved file that other lines name (`\addplot table {data/x.dat}`, `\csvreader`, quoted names) broke the build and nothing was said; those lines are now mentioned in the dialog, or else in the notice.
- Moving `strasse.tex` rewrote `\input{straße}`. No other file of the branch compared paths that way.
- An agent's edit whose file moves while a window applies it is recorded at the file's new place, so Undo finds it: its row is there (as an undone one) while the window is asked, and the move's own transaction updates it.
- `\input` inside `\verb`, `verbatim` and listings is no longer updated. A `%` inside `\verb` no longer hides the rest of its line from a move.
- A replaced image arrives in the Recycle Bin as `.plot.png.<12 digits>.studio-old`; under the short name only where the long one would pass 259 characters.
- A session file that is busy is tried again, and one that can't be read no longer stops the move: the tabs stored in it then keep their old paths. One that can be read but not written (another program holds it open) still fails the move, which is undone.
- A file that vanishes while it is read is "not found", not an internal error (older than this phase).
- Entering a project from the project list reads the session again, so tabs of files that another window moved come back.
- An interrupted rename or edit is no longer counted as done when a move is undone, and an interrupt in one step of the undoing doesn't stop the others.
- Tests: the double clicks land on the button they must not press, and were seen to fail without the guard; on a machine too slow for a double click the test is skipped and says so. The OneDrive test, still not run, also looks straight after the move.
- Not done, as decided: builds wait while a move is planned.

## Checks made

- Real MiKTeX builds of moved projects, Task 3: 11 passed on the first version, then after the lookup order changed 14 with pdfLaTeX, 2 with XeLaTeX and 2 with LuaLaTeX.
- Fast set, each run on the task's final commit unless said otherwise: base 2054 passed, 2 skipped; Task 1 2248; Task 2 2307; Task 3 2439 passed and 3 failed on a machine that two other jobs were loading (an instance file briefly unreadable, a 5 s time limit, a locked file; all three passed four times out of four on a clean copy, and in every later run); Task 4 2512; Task 6 2517; Task 9 2922. All with 2 skipped.
- Frontend suite: base 577; Task 5 633; Task 6 664; Task 7 755; Task 10 819.
- Watched: `test_rename_succeeds_when_folder_is_held_briefly` failed once in Task 2 with Windows error 32 in the test's own `open`, and passed in seven later tries.
- Journey J9 (real Edge): two files selected with Ctrl+click and dragged onto `chapters/`; the dialog lists the two lines and nothing has changed yet; Move and update rewrites them; the second window's tab is on `chapters/one.tex`, and what is typed there is saved in the new place; `plot.png` goes to `figures/` by keyboard only, from the row where the first move left the focus; the build's PDF shows both chapters.
- Beside J9: Esc during a drag, a drop on the editor, a closed folder that opens after 0.8 s, the empty area; a drop on the last row, under the drop label; Enter held in Move to… with a clash following; Cancel on a clash; a double click on Replace with two clashes; F2 with a path update; unsaved typing in a second window, whose drafts never reach the backend.
- Journey J10: a ZIP holding `../evil.tex` is refused by name and leaves nothing; a ZIP with one top folder and a `latexmkrc` opens as Restricted, with the banner, and builds.
- Beside J10: a taken name; a double click on Import with a ZIP without `.tex`; Cancel while unpacking; the backend killed while unpacking, and started again.
- Window sizes (8 combinations of size, scaling and interface scale): the project list with the new button; the import dialog idle, refused with ten long names and running; the folder list; the move dialog with 30 long lines, its buttons in view before and after the arrow and End keys scroll the lines.
- The new browser tests were run against a frontend broken on purpose. Without the 500 ms guard the double-click test on Replace fails; without the held-key guard the Enter test fails; with a drop label that takes the mouse, and with a folder that opens after 0.1 s, their tests fail. The double click on Import passed without the guard, because its second click fell beside the question's button; since the fix wave it falls on that button, and both double-click tests fail without the guard.
- The journeys found no fault in the app. Three failures while they were being written were the tests' own: a synthetic drag tells the page of a row it has just entered only once; in a narrow window a plain click on a file closes the files drawer; and a row was pressed while the tree was still being read again after a move. A user who presses in that moment also drags the file that is under the pointer by then; the notice names it.
- The logic of the OneDrive test ran once on a temporary folder with the cloud state faked, which shows only that the test itself works. It calls `apply_move` directly, so it says nothing of the file watcher of a running app; the older OneDrive test covers that one, without a move.

## Deferred minor findings

Sorted by the whole-branch review: those marked "settled" went into the fix wave, the others stay.

Task 1
- The "beside" check in `refs.py` compares whole hits, so a line can be listed without need; it looks in each file's own folder, not the subfile's.
- `\subfile` with `\documentclass[..]{subfiles}`, or `\@input{\jobname.#1}` in a class, lists `\includeonly` in independent main files.
- Planning time grows with main files times references (40 main files and 2000 `\input`: 8 s).
- `%` inside `\verb` hides the rest of its line: settled. `\gappto\input@path` and `\let` aliases are not counted.

Task 2
- A `.tex` or style file that is a link is neither searched nor mentioned.
- Keep both for `A (2).png` onto a taken `a.png` plans a rename of itself that changes only the case.
- Two items through one link give two blocks.
- Main files deeper than four levels, or beyond 2000 files, are not detected.

Task 3
- Undoing can move another program's file that has appeared at the new name, and writes back the whole earlier session file.
- A damaged draft of a moved file stays under the old name and is only logged.
- Drives that give files no number were not looked at.

Task 4
- `except Exception` in `move.py`'s rename should be `BaseException`: an interrupted rename counts as done. Settled.
- Two tabs that share a window id (a duplicated browser tab) count as one window, so the other one's unsaved file isn't reported.

Task 5
- The note that a file was created again is never cleared and can speak up much later; there is a false notice when that happens during a move.
- A clean tab recreated in that race comes back unsaved; a draft whose deletion fails stays.
- F8 starts from the beginning after a move.
- A window whose connection is down during a move shows its tabs as deleted (their text is kept).

Task 6
- An item renamed twice quickly drops out of the selection if the tree is read first.
- The Right key does nothing on an open folder whose first child is hidden by Hide unused (older).

Task 7
- Replace isn't tied to the file that was shown: if another file takes the name meanwhile, that one is replaced (and can be restored).
- A swap onto the clash's name made inside MyLaTeX isn't noticed.
- Held Space no longer scrolls the line list; a rename whose dialog goes with the tree says "moved"; the clash dialogs of uploads have no double-click guard (older).
- With a double-click time above 500 ms in Windows, a slow double click can reach the next dialog.

Task 8
- Volume labels and folder attributes from DOS pass as files; the speed test is slow and its comment wrong; the corpus test uses `eval`.

Task 9
- If registering fails and taking the folder back fails too, the finished folder stays unregistered; so it does after a crash between the last rename and registering, and nothing says so.
- A note is dropped when its folder's parent is missing but the drive is there.

Task 10
- A project of the same name imported elsewhere at about the same time can be taken for a cancelled import, if this window's list is stale.
- A finished import registered more than about 5 s after a cancel shows only at the list's next reload.

Whole-branch review
- Builds wait while a move is being planned (Ruling 53).

Fix wave
- A mention gives the file's path before the move, as the other lists in the notice do.
- `loaded` in the session store is used by its tests only.
- Skipping shown text can hide a real `\input` from a move, with nothing said: after `\Verb|\begin{verbatim}|` or a short `|\begin{verbatim}|` when a real `verbatim` follows later, and in a `comment` environment the project makes with `\def` or `\newtcolorbox`.
- A main file moved away from its data: image paths are updated, but `\addplot table {data/x.dat}` is neither edited nor mentioned, since the data file itself didn't move. A second name on a line that is already listed isn't mentioned either.
- A name without its extension or in TeX's escaped form (`my\_data.dat`) isn't mentioned.
- If saving the session fails, entering a project again can bring back older tabs; drafts are not affected.
- If the app is killed while a window is asked for an agent's edit, an `undone` row without text stays in the database; nothing shows it. The live event for such an edit can carry the old path; the record is right.

Seen by the implementers, not decided
- The notice after a move lists every unread or cloud-only file and can get tall.
- A moved folder that was open is closed at its new place.

## Next

- `scripts/release_check.py` (run by the user), the mirror to the public repository and the release wait for the user's word and follow `docs/releasing.md`.
