# Connecting an agent to MyLaTeX

An agent connects to MyLaTeX through `mylatex mcp`, a small MCP server that talks to the project folder you have open. The agent can read your files, propose edits, compile and read the problems. You keep or undo each change in the editor.

Before you start:

1. Install MyLaTeX and MiKTeX as the README describes, with MiKTeX's "Install missing packages on-the-fly" set to **Never**.
2. Run `mylatex` once in your project folder, so MyLaTeX knows it is a project.
3. Start your agent in that same folder. An agent started in a folder that holds several projects lists them, and connects to the one you name with `use_project`.

## Claude Code

Add the marketplace and install the plugin:

```
/plugin marketplace add falahi1/mylatex
/plugin install mylatex@mylatex-marketplace
```

The plugin adds the `mylatex` server and a short skill that tells Claude how to work: read, propose an edit with a reason, compile, read the problems.

## Gemini CLI

```
gemini extensions install https://github.com/falahi1/mylatex
```

The extension adds the `mylatex` server and the same instructions as a context file.

## Codex

Add the server with one command:

```
codex mcp add mylatex -- mylatex mcp
```

Or add it to `~/.codex/config.toml` yourself:

```toml
[mcp_servers.mylatex]
command = "mylatex"
args = ["mcp"]
```

Codex does not load a skill from MyLaTeX, so give it the instructions through `AGENTS.md`. Codex reads `AGENTS.md` from `~/.codex` and from each folder between your project root and the folder you start it in. Put the text below in the `AGENTS.md` in your project folder:

````markdown
## Working on LaTeX with MyLaTeX

The `mylatex` MCP server is connected to the project folder the user has open in MyLaTeX. You see the live text, including unsaved typing, and the user sees every change you make.

If a tool says this folder isn't a MyLaTeX project but lists the projects it holds, you were started in a folder above them. Ask the user which project to work on, unless they have said, and call `use_project` with its folder. The other tools then act on that project.

The loop:

1. Read before you change anything. Use `project_info` for the main file and the file list, `read_file` for text (at most 400 lines per call; use `start` and `end` for a range) and `search` to find a phrase. `changes_since` shows what the user changed since you last looked.
2. Propose an edit with `propose_edit`. Give the exact text to replace, the new text and a one-line reason. The old text must occur exactly once. If it is refused, read the file again. Use `create_file` for a new file such as a `.bib` file or a chapter.
3. Run `compile`. It saves the open files, builds the project and returns the status and the top problems.
4. Read the result. Use `problems` for the full list and `build_log` for the end of the log or the part around a line. Fix what is wrong with another small edit, then compile again.

`pending_changes` lists your changes that are still waiting for the user's decision.

Rules:

- Make small edits. Never rewrite a whole file.
- Always give a reason with each edit. The user reads it.
- The user keeps or undoes each change. Do not assume a change is kept, and do not ask the user to approve it in chat.
- Compiles by an agent are built in a restricted mode (no project `latexmkrc`, no shell escape). If a project needs those, ask the user to compile themselves.
- Never touch MiKTeX or its settings, and never install LaTeX packages. If a package is missing, tell the user which one so they can install it.
- Stay inside the project folder.

If the `mylatex` command is not found, MyLaTeX is not installed. Tell the user to run `pipx install mylatex`, to install MiKTeX with "Install missing packages on-the-fly" set to Never (or Ask me first), and to run `mylatex` once in the project folder. Then start the agent again in that folder.
````

## Other MCP apps

Any app that can start a stdio MCP server can use MyLaTeX. Add a server with:

- command: `mylatex`
- arguments: `mcp`
- working folder: your project folder

The app must start the command in the project folder. If it cannot set a folder, start the app itself from that folder.

## Local models

A model running on your own computer can work with MyLaTeX if the app around it supports MCP. Use the settings in "Other MCP apps". MyLaTeX has only eleven tools with short descriptions, which helps smaller models:

| Tool | What it does |
|---|---|
| `project_info` | Project name, main file, engine and the file list |
| `read_file` | A file's live text with line numbers |
| `search` | Find a phrase in the project |
| `changes_since` | What changed since the agent last looked |
| `propose_edit` | Replace an exact piece of text, with a reason |
| `create_file` | Create a new text file |
| `compile` | Build the project and return the top problems |
| `problems` | Problems of the latest build |
| `build_log` | The end of the build log, or the part around a line |
| `pending_changes` | The agent's changes still waiting for Keep or Undo |
| `use_project` | Choose a project when the agent started in a folder that holds several |

Small models do better with a short, direct instruction. Paste the `AGENTS.md` text above into the app's system prompt or rules file if it has one.
