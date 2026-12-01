"""Write the brand files from studio.brand: the favicon, the README banners and the social preview image.

Run from the repository root: python scripts/make_brand.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from studio import brand  # noqa: E402

TAGLINE = "Edit LaTeX with your AI agent, on your own computer"


def _edge() -> str | None:
    found = shutil.which("msedge")
    if found:
        return found
    for base in ("ProgramFiles(x86)", "ProgramFiles"):
        import os
        root = os.environ.get(base)
        if root and (Path(root) / "Microsoft/Edge/Application/msedge.exe").is_file():
            return str(Path(root) / "Microsoft/Edge/Application/msedge.exe")
    return None


def _social_preview(png: Path) -> None:
    edge = _edge()
    if edge is None:
        print("Microsoft Edge not found: skipped assets/social-preview.png")
        return
    html = ('<!doctype html><meta charset="utf-8"><style>html,body{margin:0;height:100%;background:#0D1117}'
            'body{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px}'
            'svg{width:1000px;height:auto}p{margin:0;color:#F0F2F5;font:32px "Segoe UI",sans-serif}</style>'
            f'{brand.svg("dark", False)}<p>{TAGLINE}</p>')
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "preview.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([edge, "--headless", f"--screenshot={png}", "--window-size=1280,640", page.as_uri()],
                       check=True, capture_output=True, timeout=60)
    print(f"wrote {png}")


def main() -> None:
    (ROOT / "assets").mkdir(exist_ok=True)
    files = {
        ROOT / "frontend/public/favicon.svg": brand.icon_svg(),
        ROOT / "assets/banner-dark.svg": brand.svg("dark", True),
        ROOT / "assets/banner-light.svg": brand.svg("light", True),
    }
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    _social_preview(ROOT / "assets/social-preview.png")


if __name__ == "__main__":
    main()
