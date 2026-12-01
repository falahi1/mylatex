"""The install and Recycle Bin tests run only by explicit option. Checked with --collect-only, which runs
no test."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = "tests/backend/test_tex_env.py::test_install_flow_installs_the_owning_package"
RECYCLE = "tests/backend/test_ops.py::test_real_recycle_bin"


def collected(*args):
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args,
                        "tests/backend/test_tex_env.py", "tests/backend/test_ops.py"],
                       cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode in (0, 5), r.stdout + r.stderr  # 5: every test deselected
    return {line.strip() for line in r.stdout.splitlines()}


@pytest.mark.parametrize("args", [[], ["-m", "not tex"], ["-m", "miktex_install or recycle_bin"]])
def test_install_and_recycle_bin_tests_are_not_selected_without_their_option(args):
    found = collected(*args)
    assert INSTALL not in found and RECYCLE not in found
    assert "tests/backend/test_ops.py::test_tree_shape_and_order" in found or args[-1:] == ["miktex_install or recycle_bin"]


def test_each_option_selects_its_tests():
    found = collected("-m", "miktex_install or recycle_bin", "--run-miktex-install", "--run-recycle-bin")
    assert INSTALL in found and RECYCLE in found
    found = collected("-m", "not tex", "--run-recycle-bin")
    assert RECYCLE in found and INSTALL not in found
