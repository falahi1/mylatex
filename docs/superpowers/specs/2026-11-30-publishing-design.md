# MyLaTeX: publishing, branding and launch (short design)

Date: 2026-11-30. Status: approved by the user 2026-11-30. Adds to Part C of
`2026-11-28-agent-integration-design.md`; nothing there is reopened.

## Why

Strangers should find MyLaTeX, install it in one command, connect their AI agent, and see at a glance what
makes it different: you and your agent edit the same LaTeX project, every agent edit is visible and
reversible, and nothing leaves your computer.

Who it helps: students writing a thesis or report in LaTeX on Windows (install pain, lost PDFs, OneDrive);
researchers who already use Claude Code, Codex or Gemini CLI and want help without silent rewrites; anyone
who wants Overleaf's comfort without uploading unpublished work.

## Decisions (the user's)

- **Public identity:** GitHub account `falahi1`; repository `github.com/falahi1/mylatex` (name checked free
  2026-11-30). Credit "Fazley Alahi (falahi1)" in the MIT licence (`Copyright (c) 2026 Fazley Alahi`), the
  package author field and the README. The email stays private: commits use the GitHub no-reply address.
- **"How this was built"** section in the README: designed and directed by Fazley Alahi, built with Claude
  Code through written designs, plans and reviews; `docs/superpowers/` is the record.
- **Banner:** bold pixel letters "MyLaTeX" (lowercase y, a, e on one baseline, the y's tail below), a
  backslash in front, "My" and the backslash in Claude's orange `#D97757`, "LaTeX" white, a dark offset
  shadow; on light backgrounds "LaTeX" is `#1f2328`. No gradient.
- **Icon:** the orange backslash on dark, from the same pixels; a plain backslash at tab size.

## Where it is published

| Place | What | Who acts |
|---|---|---|
| GitHub `falahi1/mylatex` (fresh repository) | code, README, licence; also the Claude Code plugin marketplace | user creates the repository and pushes, on my prepared snapshot |
| PyPI `mylatex` | the app: `pipx install mylatex` | user creates the PyPI account (2FA); upload method chosen in the plan |
| Claude Code | `/plugin marketplace add falahi1/mylatex`, `/plugin install mylatex` | from the repository |
| Gemini CLI | extension installed from the repository URL | from the repository |
| Codex, local models | config snippets in the README | README |
| MCP directories (for example the official MCP Registry) | a listing after the first release | user submits |
| Anthropic's plugin directory | submission once there are a few users | later |

Formats and submission steps for each are checked against current documentation when the plan is written
[A].

## Branding in the app

- `mylatex` prints the banner when stdout is a terminal at least as wide as the banner, colours on; a
  one-line "MyLaTeX 0.1.0" otherwise, and plain text when `NO_COLOR` is set or output is redirected.
  `mylatex mcp` never prints it (stdout is the MCP channel).
- The app window and browser tab use the icon (favicon and the Edge app window).
- GitHub preview card (1280 × 640) and README header use the banner image.

## Launch

- README opens with a short demo GIF: an agent edits a chapter, the change bar appears, Keep, the PDF
  rebuilds. Recorded with the user on a sample project (never the user's own documents).
- Posts drafted for the user to publish: r/LaTeX, r/ClaudeAI, Show HN, and student/thesis communities.
  Angle: a local, free, private Overleaf-style editor for Windows that your AI agent works in with you.

## Before the first push (from Part C, unchanged)

Fresh snapshot with no history; checked for personal details (email, user paths, private names other than
the credit line) before the first push; MIT everywhere; pipx install of the built package tested as a
stranger would.

## Not in scope

Mac/Linux, a Windows installer, reference management, paid hosting or a website (the README is the site).

## My calls

- Banner width rule and the `NO_COLOR`/redirect behaviour.
- PyPI and GitHub accounts, pushes, uploads and posts are the user's actions; I prepare and check.
- Demo recorded on a sample project, not real documents.
