"""scripts/release_check.py: the maintainer's local pre-release check. Unit tests only: no MiKTeX, no browser, and no
git except on a throwaway repository made in tmp_path."""
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "release_check.py"


def load_script():
    spec = importlib.util.spec_from_file_location("release_check_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = load_script()


# ---------------------------------------------------------------- preconditions

def test_refuses_git_bash():
    r = rc.refusals({"MSYSTEM": "MINGW64"}, "", "0.1.4", "0.1.4", "never")
    assert len(r) == 1 and "PowerShell" in r[0]


def test_refuses_uncommitted_changes():
    r = rc.refusals({}, " M backend/studio/cli.py\n?? scratch.txt\n", "0.1.4", "0.1.4", "never")
    assert len(r) == 1 and "uncommitted" in r[0] and "scratch.txt" in r[0]


def test_refuses_stale_installed_version():
    r = rc.refusals({}, "", "0.1.3", "0.1.4", "never")
    assert len(r) == 1 and "pip install -e . --no-deps" in r[0]


@pytest.mark.parametrize("setting", ["ask", "always", "unknown"])
def test_refuses_auto_install_other_than_never(setting):
    r = rc.refusals({}, "", "0.1.4", "0.1.4", setting)
    assert len(r) == 1 and setting in r[0] and "Never" in r[0] and "never changes" in r[0]


def test_all_refusals_are_listed_together():
    assert len(rc.refusals({"MSYSTEM": "MSYS"}, "?? x\n", None, "0.1.4", "ask")) == 4


def test_no_refusal_when_all_is_well():
    assert rc.refusals({}, "", "0.1.4", "0.1.4", "never") == []


# ---------------------------------------------------------------- the tree comparison

def test_git_tree_of_a_real_repo_and_of_a_plain_folder(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.txt").write_text("a", encoding="utf-8")
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), *ident, "commit", "-q", "-m", "one"], check=True)
    (tmp_path / "plain").mkdir()
    assert re.fullmatch(r"[0-9a-f]{40}", rc.git_tree(repo))
    assert rc.git_tree(tmp_path / "plain") is None
    assert rc.git_tree(tmp_path / "missing") is None


def test_compare_trees_same():
    o = rc.compare_trees("a" * 40, Path("pub"), "a" * 40)
    assert o.status == "PASS" and o.name == "same tree as public"


def test_compare_trees_different_names_both():
    o = rc.compare_trees("a" * 40, Path("pub"), "b" * 40)
    assert o.status == "FAIL" and "a" * 12 in o.note and "b" * 12 in o.note


def test_compare_trees_public_unreadable():
    o = rc.compare_trees("a" * 40, Path("pub"), None)
    assert o.status == "FAIL" and "pub" in o.note and "--public" in o.note
