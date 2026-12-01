import type { BuildSummary, TexStatus } from "../../api/types";

const DAY_MS = 86_400_000;

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** "14:07" today, "Yesterday", "3 days ago" within a week, otherwise the date. */
export function formatWhen(iso: string, now: Date = new Date()): string {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "–";
  const days = Math.round((startOfDay(now) - startOfDay(t)) / DAY_MS);
  if (days <= 0) return t.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
  if (days === 1) return "Yesterday";
  if (days < 7) return `${days} days ago`;
  return t.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export type BuildKind = "built" | "failed" | "other" | "never";

export function describeBuild(b: BuildSummary | null | undefined, now: Date = new Date()): { kind: BuildKind; text: string } {
  if (!b) return { kind: "never", text: "Never built" };
  const when = formatWhen(b.finished_at ?? b.created_at, now);
  if (b.status === "succeeded" || b.status === "succeeded_with_warnings") return { kind: "built", text: `Built · ${when}` };
  if (b.status === "failed") return { kind: "failed", text: `Failed · ${when}` };
  if (b.status === "cancelled") return { kind: "other", text: `Cancelled · ${when}` };
  return { kind: "other", text: "Building…" };
}

/** "4.86a" from "Latexmk, John Collins, 4.86a. Version 4.86a"; "5.38" from "...(v5.38.2) built for..." */
export function shortVersion(line: string | null): string | null {
  if (!line) return null;
  const perl = /\(v(\d+\.\d+)[\d.]*\)/.exec(line);
  if (perl) return perl[1];
  return /(\d+\.\d+[0-9a-z]*)/.exec(line)?.[1].replace(/\.$/, "") ?? null;
}

const REQUIRED = ["latexmk", "pdflatex", "kpsewhich", "perl"] as const;
const LABELS: Record<string, string> = { latexmk: "latexmk", perl: "Perl", biber: "Biber", pdflatex: "pdfLaTeX", kpsewhich: "kpsewhich" };

export function missingTool(tex: TexStatus): string | null {
  return REQUIRED.find((n) => !tex.tools[n]?.path) ?? null;
}

export function toolLabel(name: string): string {
  return LABELS[name] ?? name;
}

/** "MiKTeX · latexmk 4.86a · Perl 5.38 · Biber 2.20" from what the backend reports. */
export function texSummary(tex: TexStatus): string {
  const parts: string[] = [];
  if (tex.tools.miktex?.path) parts.push("MiKTeX");
  for (const n of ["latexmk", "perl", "biber"]) {
    const t = tex.tools[n];
    if (!t?.path) continue;
    const v = shortVersion(t.version);
    parts.push(v ? `${toolLabel(n)} ${v}` : toolLabel(n));
  }
  return parts.join(" · ");
}

/** "12 files" / "1 file". */
export function fileCount(n: number): string {
  return n === 1 ? "1 file" : `${n} files`;
}

/** "340 B", "12.4 KB", "3.1 MB" (1024-based, as Explorer shows them). */
export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}
