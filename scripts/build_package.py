"""Build the wheel: build the interface, copy it into the package, run pip wheel."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def clean_build_leftovers(root: Path) -> None:
    """Remove the interface copy in the package and setuptools' build folder.

    A left-over backend/studio/web would shadow frontend/dist for source runs,
    and a left-over build/ puts stale files into later wheels.
    """
    shutil.rmtree(root / "backend" / "studio" / "web", ignore_errors=True)
    shutil.rmtree(root / "build", ignore_errors=True)


def main() -> int:
    npm = shutil.which("npm")
    if npm is None:
        print("npm was not found. Install Node.js first.", file=sys.stderr)
        return 1
    subprocess.run([npm, "--prefix", str(ROOT / "frontend"), "run", "build"], check=True)
    clean_build_leftovers(ROOT)
    try:
        shutil.copytree(ROOT / "frontend" / "dist", ROOT / "backend" / "studio" / "web")
        subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", "dist"], cwd=ROOT, check=True)
    finally:
        clean_build_leftovers(ROOT)
    wheels = sorted((ROOT / "dist").glob("mylatex-*.whl"), key=lambda p: p.stat().st_mtime)
    print(wheels[-1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
