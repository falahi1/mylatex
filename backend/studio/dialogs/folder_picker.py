"""Child program: shows the native folder dialog and prints one JSON line {"path": str | null}, or
{"error": "no_tkinter"} when this Python has no Tk."""
import argparse
import json


def format_result(selected: "str | tuple") -> str:
    """Tk returns "" or () on cancel; otherwise a path with forward slashes."""
    if not selected:
        return json.dumps({"path": None})
    return json.dumps({"path": str(selected).replace("/", "\\")})


NO_TKINTER = json.dumps({"error": "no_tkinter"})


def main() -> None:
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        print(NO_TKINTER, flush=True)
        return

    parser = argparse.ArgumentParser()
    parser.add_argument("--title", required=True)
    parser.add_argument("--initial")
    args = parser.parse_args()
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    selected = filedialog.askdirectory(parent=root, title=args.title, initialdir=args.initial, mustexist=True)
    root.destroy()
    print(format_result(selected), flush=True)


if __name__ == "__main__":
    main()
