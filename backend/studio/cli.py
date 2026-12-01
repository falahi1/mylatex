"""The `mylatex` command. Kept light: it never imports the server (FastAPI, uvicorn), so it starts at once."""
import argparse
import sys
from pathlib import Path

import studio
from studio.brand import print_banner
from studio.config import default_data_dir, instance_file
from studio.instance import open_window, probe, read_instance, start_backend, window_url


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mylatex",
        usage="mylatex [folder] [--version]\n       mylatex mcp",
        description="MyLaTeX. Open a LaTeX folder in the MyLaTeX window.",
        epilog="mylatex mcp: the MCP server that AI agents start, run in the project folder. "
               "To open a folder named mcp, write ./mcp.",
    )
    parser.add_argument("folder", nargs="?", default=".", help="the folder to open (default: the current folder)")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["mcp"]:
        from studio import mcp_bridge  # only here: the MCP SDK takes a while to load
        return mcp_bridge.main()
    args = _parser().parse_args(argv)
    if args.version:
        print(f"mylatex {studio.__version__}")
        return 0
    if Path(args.folder).is_file():
        print(f"This is a file, not a folder: {args.folder}", file=sys.stderr)
        return 2
    if not Path(args.folder).is_dir():
        print(f"This folder doesn't exist: {args.folder}", file=sys.stderr)
        return 2
    print_banner(sys.stdout, studio.__version__)  # not for `mcp`: its stdout carries the protocol
    folder = str(Path(args.folder).resolve())
    # Only the instance file: working out the build root here could make folders and set their ACLs.
    info = read_instance(instance_file(default_data_dir()))
    if info is not None and probe(info):
        open_window(window_url(info.port, info.token, folder))
    else:
        try:
            start_backend(folder)
        except OSError:  # FileNotFoundError: a Python without pythonw.exe
            print(f"Can't start MyLaTeX: pythonw.exe wasn't found next to {Path(sys.executable).parent}. "
                  "Reinstall with pipx install mylatex.", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
