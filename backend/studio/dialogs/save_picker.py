"""Child program: shows the native Save-as dialog and prints one JSON line {"path": str | null}, or
{"error": "no_tkinter"} when this Python has no Tk."""
import argparse

from studio.dialogs.folder_picker import NO_TKINTER, format_result


def main() -> None:
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        print(NO_TKINTER, flush=True)
        return

    parser = argparse.ArgumentParser()
    parser.add_argument("--title", required=True)
    parser.add_argument("--initial-dir", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    # Windows asks before replacing an existing file (confirmoverwrite).
    selected = filedialog.asksaveasfilename(parent=root, title=args.title, defaultextension=".pdf",
                                            filetypes=[("PDF", "*.pdf")], initialdir=args.initial_dir,
                                            initialfile=args.name, confirmoverwrite=True)
    root.destroy()
    print(format_result(selected), flush=True)


if __name__ == "__main__":
    main()
