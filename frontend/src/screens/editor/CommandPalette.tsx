import { Picker, type PickerItem } from "./Picker";

export interface PaletteCommand extends PickerItem {
  run: () => void;
}

interface CommandPaletteProps {
  commands: PaletteCommand[];
  onClose: () => void;
}

/** Ctrl+Shift+P: every command with its shortcut. */
export function CommandPalette({ commands, onClose }: CommandPaletteProps) {
  return (
    <Picker
      title="Command palette"
      placeholder="Type a command…"
      emptyText="No command matches."
      items={commands}
      onPick={(id) => commands.find((c) => c.id === id)?.run()}
      onClose={onClose}
    />
  );
}
