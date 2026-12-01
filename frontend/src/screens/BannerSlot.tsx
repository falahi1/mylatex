import { useEffect, useState, type ReactNode } from "react";
import { Banner } from "../components/Banner";
import { useConnection } from "../stores/connection";
import { unsavedTexts } from "../stores/editor";
import { reloadInterface, useUpdate } from "../update";
import { AppNoticeBanners, PackageListBanner } from "./AppBanners";
import { CrashNotice } from "./CrashNotice";
import { DraftsBanner } from "./DraftsBanner";
import { TexBanners } from "./TexBanners";

/** After this long out of contact, the down bar offers to copy the unsaved text, in case reconnecting fails. */
export const RESCUE_AFTER_MS = 30_000;

/**
 * Spec 12: the window's banners, one at a time in this order: lost contact, a new interface, the TeX banners, the package list, disk full, the crash notice, the start-up notices.
 * Each screen renders it directly under its top bar.
 */
export function BannerSlot() {
  const down = useConnection((s) => s.state === "down");
  if (down) return <DownBanner />;
  return (
    <UpdateBanner
      fallback={
        <TexBanners
          fallback={
            <PackageListBanner fallback={<DraftsBanner fallback={<CrashNotice fallback={<AppNoticeBanners />} />} />} />
          }
        />
      }
    />
  );
}

export function UpdateBanner({ fallback }: { fallback: ReactNode }) {
  const updated = useUpdate((s) => s.updated);
  const blocked = useUpdate((s) => s.reloadBlocked);
  if (!updated) return <>{fallback}</>;
  return (
    <Banner kind="info" action={{ label: "Reload", onClick: () => void reloadInterface() }}>
      {blocked
        ? "Your latest edits aren't stored as a draft yet. Try Reload again."
        : "MyLaTeX was updated. Reload to use the new version."}
    </Banner>
  );
}

function DownBanner() {
  const [rescue, setRescue] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setRescue(true), RESCUE_AFTER_MS);
    return () => clearTimeout(t);
  }, []);

  async function copy() {
    const files = unsavedTexts();
    try {
      await navigator.clipboard.writeText(files.map((f) => `=== ${f.path} ===\n${f.text}\n`).join(""));
      setCopied(`Copied ${files.length} ${files.length === 1 ? "file" : "files"}.`);
    } catch {
      setCopied("Couldn't copy to the clipboard.");
    }
  }

  return (
    <Banner kind="down" action={rescue ? { label: "Copy unsaved text", onClick: () => void copy() } : undefined}>
      Lost contact with the app. Your edits are still in this window, so don't close it. Saving and compiling are paused.
      Start MyLaTeX again by running `mylatex` in your project folder; this window reconnects by itself.{copied && ` ${copied}`}
    </Banner>
  );
}
