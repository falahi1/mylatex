"""Install the pinned dependencies from pyproject.toml into the running interpreter's environment."""
import subprocess
import sys
import tomllib
from pathlib import Path


def main(argv: list[str]) -> int:
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    deps = list(project["dependencies"])
    if "--dev" in argv:
        deps += project["optional-dependencies"]["dev"]
    return subprocess.call([sys.executable, "-m", "pip", "install", *deps])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
