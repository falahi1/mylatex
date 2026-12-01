// Graphite colour tokens (spec 4.1). tokens.css defines the same values as CSS variables;
// a test keeps the two in step.
export type TokenName =
  | "bg-app" | "bg-panel" | "bg-editor" | "bg-elevated" | "bg-pdf" | "bg-hover" | "bg-selected"
  | "text-selection" | "border-subtle" | "border-strong" | "border-control"
  | "text-primary" | "text-secondary" | "text-tertiary"
  | "accent" | "accent-hover" | "text-on-accent" | "accent-bar" | "accent-text" | "focus"
  | "error" | "error-bg" | "error-strong" | "warning" | "warning-bg" | "success"
  | "info" | "info-bg" | "diff-add" | "diff-del"
  | "syntax-command" | "syntax-argument" | "syntax-math" | "syntax-comment"
  | "agent-claude" | "agent-codex" | "agent-gemini" | "agent-other"
  | "scrim";

/** An agent's changed lines are tinted with this much of its colour over bg-editor (color-mix in srgb). */
export const AGENT_TINT_PERCENT = 12;

export const TOKENS: Record<"light" | "dark", Record<TokenName, string>> = {
  light: {
    "bg-app": "#f3f4f6", "bg-panel": "#f7f8fa", "bg-editor": "#ffffff", "bg-elevated": "#ffffff",
    "bg-pdf": "#e9ebee", "bg-hover": "#eceef2", "bg-selected": "#dde7fb", "text-selection": "#c8dafc",
    "border-subtle": "#e1e4e8", "border-strong": "#cdd2d8", "border-control": "#7a8189",
    "text-primary": "#1f2328", "text-secondary": "#59636e", "text-tertiary": "#5f6670",
    "accent": "#2563eb", "accent-hover": "#1d4fd8", "text-on-accent": "#ffffff", "accent-bar": "#2563eb", "accent-text": "#1d4fd8", "focus": "#2563eb",
    "error": "#c62828", "error-bg": "#fdecec", "error-strong": "#b42318",
    "warning": "#955800", "warning-bg": "#fdf3e2", "success": "#167232",
    "info": "#1d4fd8", "info-bg": "#eaf1fe", "diff-add": "#e6f4ea", "diff-del": "#fdecec",
    "syntax-command": "#1d4fd8", "syntax-argument": "#7a3e9d", "syntax-math": "#0f7b6c", "syntax-comment": "#5f6670",
    "agent-claude": "#a8431b", "agent-codex": "#11745a", "agent-gemini": "#5b4ec9", "agent-other": "#5f6670",
    "scrim": "rgba(31,35,40,.32)",
  },
  dark: {
    "bg-app": "#181a1e", "bg-panel": "#1f2226", "bg-editor": "#1b1d21", "bg-elevated": "#24282e",
    "bg-pdf": "#15171a", "bg-hover": "#292d33", "bg-selected": "#26344d", "text-selection": "#2c4775",
    "border-subtle": "#30343a", "border-strong": "#40454d", "border-control": "#737982",
    "text-primary": "#e3e6ea", "text-secondary": "#9aa2ad", "text-tertiary": "#959da8",
    "accent": "#2f6be0", "accent-hover": "#2a60c9", "text-on-accent": "#ffffff", "accent-bar": "#3b7bf6", "accent-text": "#7aa7ff", "focus": "#7aa7ff",
    "error": "#f7837a", "error-bg": "#3a1f22", "error-strong": "#a8261d",
    "warning": "#d9a441", "warning-bg": "#33291a", "success": "#57c27a",
    "info": "#7aa7ff", "info-bg": "#1e2b42", "diff-add": "#1d3324", "diff-del": "#3a1f22",
    "syntax-command": "#7aa7ff", "syntax-argument": "#d2a8ff", "syntax-math": "#56d4bc", "syntax-comment": "#959da8",
    "agent-claude": "#f0915f", "agent-codex": "#4fc79a", "agent-gemini": "#a99cff", "agent-other": "#a3abb5",
    "scrim": "rgba(0,0,0,.5)",
  },
};
