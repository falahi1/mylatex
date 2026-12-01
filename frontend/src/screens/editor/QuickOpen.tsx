import { useMemo } from "react";
import { Picker } from "./Picker";

interface QuickOpenProps {
  /** Project-relative paths of every file in the tree. */
  files: string[];
  onOpenFile: (path: string) => void;
  onClose: () => void;
}

/** Ctrl+P: filter the project's files by name; Enter opens the first match. */
export function QuickOpen({ files, onOpenFile, onClose }: QuickOpenProps) {
  const items = useMemo(() => files.map((f) => ({ id: f, label: f })), [files]);
  return (
    <Picker
      title="Go to file"
      placeholder="File name, for example intro.tex…"
      emptyText="No file matches."
      items={items}
      onPick={onOpenFile}
      onClose={onClose}
    />
  );
}
