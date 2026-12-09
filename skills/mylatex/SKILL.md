---
description: Use for LaTeX work in a project folder opened with MyLaTeX, such as editing .tex or .bib files, compiling and fixing build errors, through the mylatex MCP tools.
---

# Working on LaTeX with MyLaTeX

MyLaTeX is a local LaTeX editor. You are connected to the project folder that the user has open in it. You see the live text, including what the user has typed but not yet saved, and the user sees every change you make.

If a tool says this folder isn't a MyLaTeX project but lists the projects it holds, you were started in a folder above them. Ask the user which project to work on, unless they have said, and call `use_project` with its folder. The other tools then act on that project.

## The loop

1. Read before you change anything. Use `project_info` for the main file and the file list, `read_file` for text (at most 400 lines per call; use `start` and `end` for a range) and `search` to find a phrase. `changes_since` shows what the user changed since you last looked.
2. Propose an edit with `propose_edit`. Give the exact text to replace, the new text and a one-line reason. The old text must occur exactly once. If it is refused, read the file again. Use `create_file` for a new file such as a `.bib` file or a chapter.
3. Run `compile`. It saves the open files, builds the project and returns the status and the top problems.
4. Read the result. Use `problems` for the full list and `build_log` for the end of the log or the part around a line. Fix what is wrong with another small edit, then compile again.

`pending_changes` lists your changes that are still waiting for the user's decision.

## Rules

- Make small edits. Never rewrite a whole file.
- Always give a reason with each edit. The user reads it.
- The user keeps or undoes each change. Do not assume a change is kept, and do not ask the user to approve it in chat.
- Compiles by an agent are built in a restricted mode (no project `latexmkrc`, no shell escape). If a project needs those, ask the user to compile themselves.
- Never touch MiKTeX or its settings, and never install LaTeX packages. If a package is missing, tell the user which one so they can install it.
- Stay inside the project folder.

## If the tools are missing

If the `mylatex` command is not found, MyLaTeX is not installed. Tell the user to run `pipx install mylatex`, to install MiKTeX with "Install missing packages on-the-fly" set to Never (or Ask me first), and to run `mylatex` once in the project folder. Then start the agent again in that folder.
