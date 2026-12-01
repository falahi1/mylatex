import { useState, type ReactNode } from "react";
import { create } from "zustand";
import { Banner } from "../components/Banner";
import { Button } from "../components/Button";
import { Dialog } from "../components/Dialog";
import { useProjects } from "../stores/projects";
import { missingTool, toolLabel } from "./projects/format";

function cantCompile(tool: string): string {
  if (tool === "perl") {
    return "Can't compile: Perl not found. latexmk needs it. Install Strawberry Perl, then press Re-check. You can keep editing.";
  }
  return `Can't compile: ${toolLabel(tool)} not found. Install MiKTeX, then press Re-check. You can keep editing.`;
}

/** Spec 12: the auto-install warning stays dismissed until the app restarts, across screens. */
const useDismissed = create<{ autoInstall: boolean }>(() => ({ autoInstall: false }));

/**
 * The TeX banners of spec section 12. One at a time: the compile error first. Shown on every screen.
 * `fallback` is the next banner in the spec's order, shown only when no TeX banner is.
 */
export function TexBanners({ fallback = null }: { fallback?: ReactNode }) {
  const tex = useProjects((s) => s.tex);
  const recheck = useProjects((s) => s.recheckTex);
  const dismissed = useDismissed((s) => s.autoInstall);
  const [help, setHelp] = useState(false);

  if (!tex) return fallback;
  const missing = missingTool(tex);
  if (missing) {
    return (
      <Banner kind="error" action={{ label: "Re-check", onClick: () => void recheck().catch(() => {}) }}>
        {cantCompile(missing)}
      </Banner>
    );
  }
  if (tex.auto_install === "never" || dismissed) return fallback;
  return (
    <>
      <Banner kind="warning" action={{ label: "How to", onClick: () => setHelp(true) }} onDismiss={() => useDismissed.setState({ autoInstall: true })}>
        MiKTeX may install packages during a build, which opens its installer window and can pause the build. Set
        "Install missing packages on-the-fly" to Never in MiKTeX Console.
      </Banner>
      <Dialog
        title="Stop MiKTeX installing packages during a build"
        open={help}
        onClose={() => setHelp(false)}
        footer={<Button onClick={() => setHelp(false)}>Done</Button>}
      >
        <ol>
          <li>Open MiKTeX Console from the Start menu.</li>
          <li>Go to Settings, then the General tab.</li>
          <li>Under "Install missing packages on-the-fly", choose Never.</li>
          <li>Come back here and press Re-check.</li>
        </ol>
        <p>The app never changes MiKTeX's settings itself.</p>
      </Dialog>
    </>
  );
}
