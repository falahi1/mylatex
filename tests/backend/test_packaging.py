import importlib.util
import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

import pytest

import studio
from studio.api import app as app_module
from studio.cli import main

REPO = Path(__file__).resolve().parents[2]


def test_frontend_dir_prefers_package_web(tmp_path, monkeypatch):
    fake_pkg = tmp_path / "studio"
    (fake_pkg / "api").mkdir(parents=True)
    monkeypatch.setattr(app_module, "_PACKAGE_DIR", fake_pkg)
    # No web/index.html in the package: the source-tree build is used.
    assert app_module.frontend_dir() == REPO / "frontend" / "dist"
    (fake_pkg / "web").mkdir()
    (fake_pkg / "web" / "index.html").write_text("<html></html>", encoding="utf-8")
    assert app_module.frontend_dir() == fake_pkg / "web"


def test_cli_version(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"mylatex {studio.__version__}"


def test_cli_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "mylatex [folder]" in capsys.readouterr().out


def test_version_matches_pyproject():
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert studio.__version__ == data["project"]["version"]


def test_pyproject_declares_mylatex_script():
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["name"] == "mylatex"
    assert data["project"]["scripts"]["mylatex"] == "studio.cli:main"
    assert "MIT" in str(data["project"]["license"])
    assert "web/**/*" in data["tool"]["setuptools"]["package-data"]["studio"]


def test_build_backend_supports_spdx_license_string():
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    # A plain SPDX string for `license` needs setuptools 77 or later.
    assert "setuptools>=77" in data["build-system"]["requires"]


def test_package_data_covers_every_tracked_non_python_file():
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = data["tool"]["setuptools"]["package-data"]["studio"]
    listed = subprocess.run(
        ["git", "ls-files", "backend/studio"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    package = PurePosixPath("backend/studio")
    needed = [PurePosixPath(p).relative_to(package) for p in listed if not p.endswith(".py")]
    assert needed, "expected at least the database migrations"
    missing = [str(p) for p in needed if not any(p.full_match(pat) for pat in patterns)]
    assert missing == []


def _project_table():
    return tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_licence_is_mit_with_credit():
    text = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 Fazley Alahi" in text


def test_package_metadata():
    project = _project_table()
    assert project["readme"] == "README.md"
    assert project["authors"] == [{"name": "Fazley Alahi"}]
    assert project["urls"]["Homepage"] == "https://github.com/falahi1/mylatex"
    assert project["urls"]["Issues"] == "https://github.com/falahi1/mylatex/issues"
    classifiers = project["classifiers"]
    assert "Operating System :: Microsoft :: Windows" in classifiers
    # `license = "MIT"` already states the licence (PEP 639); a classifier would repeat it.
    assert not any(c.startswith("License ::") for c in classifiers)


def test_readme_carries_registry_line():
    lines = (REPO / "README.md").read_text(encoding="utf-8").splitlines()
    assert "<!-- mcp-name: io.github.falahi1/mylatex -->" in lines


def test_no_email_in_metadata():
    assert "@" not in str(_project_table()["authors"])
    # The README must show `/plugin install mylatex@mylatex-marketplace`, so look for
    # address-shaped text (a dot in the domain), not for every "@".
    email = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
    for name in ("README.md", "LICENSE"):
        assert not email.search((REPO / name).read_text(encoding="utf-8")), name


def _non_https_link_targets(text):
    """Every link or image target in Markdown text that is neither https:// nor an anchor."""
    targets = (
        re.findall(r"""(?:href|src)\s*=\s*["']([^"']*)["']""", text)  # HTML, either quote
        + re.findall(r"\]\(\s*<?([^)>\s]*)", text)  # [text](target) and ![alt](target)
        + re.findall(r"(?m)^\s*\[[^\]]+\]:\s*<?(\S+?)>?\s*$", text)  # [ref]: target
        + re.findall(r"<(?![/!])([^\s<>]*[:/.@][^\s<>]*)>", text)  # <target> autolinks
    )
    return [t for t in targets if not t.startswith(("https://", "#"))]


def test_link_check_catches_every_relative_form():
    bad = {
        "double-quoted src": '<img src="assets/a.svg">',
        "single-quoted href": "<a href='docs/a.md'>x</a>",
        "inline link": "[x](docs/a.md)",
        "inline image": "![x](assets/a.png)",
        "reference definition": "[x]: docs/a.md",
        "autolink": "<docs/a.md>",
        "http autolink": "<http://example.com/a>",
    }
    for name, sample in bad.items():
        assert _non_https_link_targets(sample), name
    good = '<img src="https://e.com/a.svg"> [x](https://e.com) [y]: https://e.com [z](#top) <p>'
    assert _non_https_link_targets(good + "\n[y]: https://e.com/b\n<https://e.com>") == []


def test_readme_links_are_absolute():
    # PyPI shows the README without the repository around it, so relative links break.
    text = (REPO / "README.md").read_text(encoding="utf-8")
    assert _non_https_link_targets(text) == []
    assert "](https://" in text  # the check found real links, not nothing


def _load_build_package():
    spec = importlib.util.spec_from_file_location("build_package", REPO / "scripts" / "build_package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_package_cleanup_removes_web_copy_and_build_folder(tmp_path):
    build_package = _load_build_package()
    web = tmp_path / "backend" / "studio" / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "build" / "lib" / "studio").mkdir(parents=True)
    (tmp_path / "build" / "lib" / "studio" / "stale.py").write_text("", encoding="utf-8")
    (tmp_path / "backend" / "studio" / "app.py").write_text("", encoding="utf-8")
    build_package.clean_build_leftovers(tmp_path)
    assert not web.exists()
    assert not (tmp_path / "build").exists()
    assert (tmp_path / "backend" / "studio" / "app.py").exists()
    build_package.clean_build_leftovers(tmp_path)  # nothing left: no error
