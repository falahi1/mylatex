"""scripts/release_check.py: the maintainer's local pre-release check. Unit tests only: no MiKTeX, no browser, and no
git except on a throwaway repository made in tmp_path."""
import importlib.util
import re
import subprocess
import sys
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


# ---------------------------------------------------------------- parts and results

def test_build_parts_commands(tmp_path):
    parts = rc.build_parts("py", "npm", tmp_path, False)
    assert [p.name for p in parts] == ["interface build", "frontend tests", "backend tests", "browser tests",
                                       "OneDrive test"]
    build, front, back, browser, onedrive = parts
    assert build.command == ["npm", "--prefix", "frontend", "run", "build"] and build.junit is None
    assert front.command[:5] == ["npm", "--prefix", "frontend", "test", "--"]
    assert f"--outputFile.junit={tmp_path / 'frontend.xml'}" in front.command
    assert back.command[:3] == ["py", "-m", "pytest"]
    assert "-m" in back.command and "not browser and not onedrive" in back.command
    assert "--run-recycle-bin" in back.command and "--run-miktex-install" not in back.command
    assert back.junit == tmp_path / "backend.xml"
    assert browser.command[browser.command.index("-m", 3) + 1] == "browser"
    assert "--run-onedrive" in onedrive.command and "--run-miktex-install" not in onedrive.command
    with_install = rc.build_parts("py", "npm", tmp_path, True)
    for before, after in zip(parts, with_install):
        has = "--run-miktex-install" in after.command
        assert has == (after.name in ("backend tests", "browser tests"))
        assert [c for c in after.command if c != "--run-miktex-install"] == before.command


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_read_junit_pytest_and_vitest_shapes(tmp_path):
    py = _write(tmp_path / "py.xml",
                '<testsuites><testsuite tests="3" failures="1" errors="0" skipped="1">'
                '<testcase classname="tests.backend.test_a" name="test_b"><failure message="x"/></testcase>'
                '<testcase classname="tests.backend.test_a" name="test_c"/>'
                '<testcase classname="tests.backend.test_a" name="test_d"><skipped message="why"/></testcase>'
                '</testsuite></testsuites>')
    assert rc.read_junit(py) == rc.JunitResult(3, 1, 0, 1, ["tests.backend.test_a::test_b"])
    vt = _write(tmp_path / "vt.xml",
                '<testsuites><testsuite tests="2" failures="0" errors="0" skipped="0"/>'
                '<testsuite tests="5" failures="1" errors="1" skipped="2">'
                '<testcase classname="f.test.ts" name="t1"><error/></testcase></testsuite></testsuites>')
    assert rc.read_junit(vt) == rc.JunitResult(7, 1, 1, 2, ["f.test.ts::t1"])


def test_read_junit_missing_or_broken(tmp_path):
    assert rc.read_junit(tmp_path / "missing.xml") is None
    assert rc.read_junit(_write(tmp_path / "bad.xml", "<testsuites")) is None


def _part(junit=Path("x.xml")):
    return rc.Part("backend tests", ["x"], junit)


def test_judge_no_results_file():
    o = rc.judge(_part(), 1, 3.0, None)
    assert o.status == "FAIL" and o.note == "no results file"


def test_judge_no_junit_part_uses_exit_code():
    assert rc.judge(_part(None), 0, 1.0, None).status == "PASS"
    o = rc.judge(_part(None), 2, 1.0, None)
    assert o.status == "FAIL" and o.note == "exit code 2"


def test_judge_all_skipped_and_exit_5():
    o = rc.judge(_part(), 0, 1.0, rc.JunitResult(1, 0, 0, 1, [], "OneDrive isn't running"))
    assert o.status == "SKIP" and o.counts == "1 skipped" and o.note == "OneDrive isn't running"
    assert rc.judge(_part(), 5, 1.0, rc.JunitResult(0, 0, 0, 0, [])).status == "SKIP"


def test_judge_pass_and_fail():
    o = rc.judge(_part(), 0, 1.0, rc.JunitResult(3, 0, 0, 0, []))
    assert o.status == "PASS" and o.counts == "3 passed"
    o = rc.judge(_part(), 1, 1.0, rc.JunitResult(5, 1, 1, 1, ["a::b", "c::d"]))
    assert o.status == "FAIL" and o.failed == ["a::b", "c::d"] and o.counts == "2 passed, 2 failed, 1 skipped"
    o = rc.judge(_part(), 1, 1.0, rc.JunitResult(3, 0, 0, 0, []))
    assert o.status == "FAIL" and o.note == "exit code 1"


CHILD_PRINTS = ("import sys; sys.stdout.buffer.write('ok \u2713 \u65e5\u672c\\n'.encode('utf-8') + b'bad \\x81\\n'); "
                "sys.stdout.buffer.flush()")


def test_run_part_tees_and_decodes(tmp_path, capsys):
    log = tmp_path / "part.log"
    outcome, output = rc.run_part(rc.Part("interface build", [sys.executable, "-c", CHILD_PRINTS], None), log)
    assert outcome.status == "PASS"
    assert "ok \u2713 \u65e5\u672c" in output
    assert "ok \u2713 \u65e5\u672c" in log.read_text(encoding="utf-8")
    assert "ok \u2713 \u65e5\u672c" in capsys.readouterr().out


def test_run_part_log_has_no_doubled_carriage_returns(tmp_path):
    code = "import sys; sys.stdout.buffer.write(b'one\\r\\ntwo\\r\\n'); sys.stdout.buffer.flush()"
    log = tmp_path / "crlf.log"
    rc.run_part(rc.Part("interface build", [sys.executable, "-c", code], None), log)
    data = log.read_bytes()
    assert b"\r\r\n" not in data and data == b"one\r\ntwo\r\n"


def test_run_part_decodes_ansi_output_when_not_utf8(tmp_path, monkeypatch):
    monkeypatch.setattr(rc.locale, "getpreferredencoding", lambda do_setlocale=True: "cp1252")
    code = "import sys; sys.stdout.buffer.write('café\\n'.encode('cp1252')); sys.stdout.buffer.flush()"
    outcome, output = rc.run_part(rc.Part("interface build", [sys.executable, "-c", code], None), tmp_path / "a.log")
    assert "café" in output and "�" not in output


class _EmptyProc:
    pid = 1
    stdout = iter([])

    def wait(self, timeout=None):
        return 0


def test_run_part_gives_the_child_no_console_stdin(tmp_path):
    seen = {}

    def popen(*args, **kwargs):
        seen.update(kwargs)
        return _EmptyProc()

    rc.run_part(rc.Part("interface build", ["x"], None), tmp_path / "n.log", popen=popen)
    assert seen["stdin"] is subprocess.DEVNULL


def test_run_part_reads_junit_and_judges(tmp_path):
    xml = tmp_path / "r.xml"
    code = f"open({str(xml)!r}, 'w').write('<testsuite tests=\"2\" failures=\"0\" errors=\"0\" skipped=\"0\"/>')"
    outcome, _ = rc.run_part(rc.Part("backend tests", [sys.executable, "-c", code], xml), tmp_path / "l.log")
    assert outcome.status == "PASS" and outcome.counts == "2 passed"
    outcome, _ = rc.run_part(rc.Part("backend tests", [sys.executable, "-c", "pass"], tmp_path / "none.xml"),
                             tmp_path / "l2.log")
    assert outcome.status == "FAIL" and outcome.note == "no results file"


class _InterruptedStdout:
    def __iter__(self):
        return self

    def __next__(self):
        raise KeyboardInterrupt


class _FakeProc:
    pid = 4321
    stdout = _InterruptedStdout()

    def wait(self, timeout=None):
        return 1


def test_run_part_interrupted(tmp_path):
    killed = []
    with pytest.raises(rc.Interrupted) as info:
        rc.run_part(rc.Part("backend tests", ["x"], tmp_path / "b.xml"), tmp_path / "b.log",
                    popen=lambda *a, **k: _FakeProc(), kill_tree=killed.append)
    assert killed == [4321]
    assert info.value.outcome.status == "FAIL" and info.value.outcome.note == "interrupted"
    assert info.value.outcome.name == "backend tests"


def test_kill_tree_runs_taskkill(monkeypatch):
    calls = []
    monkeypatch.setattr(rc.subprocess, "run", lambda cmd, **k: calls.append((cmd, k)))
    rc._kill_tree(99)
    assert calls[0][0] == ["taskkill", "/PID", "99", "/T", "/F"] and calls[0][1]["timeout"] == 15

    def boom(*a, **k):
        raise OSError("no taskkill")
    monkeypatch.setattr(rc.subprocess, "run", boom)
    rc._kill_tree(99)


def test_typing_loss_line():
    out = "x\nTyping lost when killed: a\nmore\nTyping lost when killed: b 1.0 s\n"
    assert rc.typing_loss(out) == "Typing lost when killed: b 1.0 s"
    assert rc.typing_loss("nothing\n") is None


def _outcomes():
    return [
        rc.Outcome("same tree as public", "PASS", 0.0),
        rc.Outcome("interface build", "PASS", 41.0),
        rc.Outcome("frontend tests", "PASS", 152.0, "429 passed"),
        rc.Outcome("backend tests", "FAIL", 1090.0, "1702 passed, 1 failed", ["tests.backend.test_x::test_y"]),
        rc.Outcome("browser tests", "PASS", 600.0, "25 passed"),
        rc.Outcome("OneDrive test", "SKIP", 5.0, "1 skipped", note="OneDrive isn't running"),
    ]


def test_report_layout(tmp_path):
    typing = "Typing lost when killed: browser 4.8 s, both 4.8 s, backend 0.0 s (limit 6.0 s)"
    text = rc.format_report(["MyLaTeX release check 0.1.4", "Commit b71a450"], _outcomes(), typing, False, 1868.0,
                            tmp_path)
    lines = text.splitlines()
    assert lines[0] == "MyLaTeX release check 0.1.4" and lines[1] == "Commit b71a450"
    assert any(l.startswith("FAIL  backend tests") and "1702 passed, 1 failed" in l and "1090 s" in l for l in lines)
    assert any(l.startswith("        tests.backend.test_x::test_y") for l in lines)
    assert any(l.startswith("SKIP  OneDrive test") and l.rstrip().endswith("OneDrive isn't running") for l in lines)
    assert typing in lines
    assert "Package-install tests: not run (add --run-miktex-install to include them)" in lines
    assert "Total 31 min 8 s. Result: FAIL" in lines
    assert f"Full output: {tmp_path}" in lines
    included = rc.format_report([], _outcomes(), typing, True, 59.0, tmp_path)
    assert "Package-install tests: included" in included and "Total 59 s." in included


def test_report_result_pass_and_typing_variants(tmp_path):
    ok = [o for o in _outcomes() if o.status != "FAIL"]
    assert "Result: PASS" in rc.format_report([], ok, None, False, 5.0, tmp_path)
    assert "Typing lost when killed: not measured" in rc.format_report([], ok, None, False, 5.0, tmp_path)
    no_browser = [o for o in ok if o.name != "browser tests"]
    assert "Typing lost" not in rc.format_report([], no_browser, None, False, 5.0, tmp_path)


def test_judge_crash_with_nothing_run_is_fail_not_skip():
    for code, result in ((1, rc.JunitResult(0, 0, 0, 0, [])), (2, rc.JunitResult(2, 0, 0, 2, []))):
        o = rc.judge(_part(), code, 1.0, result)
        assert o.status == "FAIL" and o.note == f"exit code {code}"


def test_run_part_ignores_a_stale_results_file(tmp_path):
    xml = tmp_path / "stale.xml"
    xml.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"/>', encoding="utf-8")
    outcome, _ = rc.run_part(rc.Part("backend tests", [sys.executable, "-c", "raise SystemExit(1)"], xml),
                             tmp_path / "s.log")
    assert outcome.status == "FAIL" and outcome.note == "no results file"


# ---------------------------------------------------------------- main

PART_NAMES = ["interface build", "frontend tests", "backend tests", "browser tests", "OneDrive test"]


def _gather_ok(public):
    return {"env": {}, "porcelain": "", "installed_version": "0.1.4", "project_version": "0.1.4",
            "auto_install": "never", "npm": "npm", "commit": "abc1234", "private_tree": "a" * 40,
            "public_tree": "a" * 40}


class _Runner:
    """A fake `run`: records the parts it is given and returns chosen outcomes."""

    def __init__(self, results=None, interrupt_on=None, output=""):
        self.results = results or {}
        self.interrupt_on = interrupt_on
        self.output = output
        self.parts, self.logs = [], []
        self.on_call = None

    def __call__(self, part, log_file):
        if self.on_call:
            self.on_call()
        self.parts.append(part)
        self.logs.append(log_file)
        if part.name == self.interrupt_on:
            raise rc.Interrupted(rc.Outcome(part.name, "FAIL", 2.0, note="interrupted"))
        status = self.results.get(part.name, "PASS")
        return rc.Outcome(part.name, status, 1.0, "1 passed"), self.output

    @property
    def names(self):
        return [p.name for p in self.parts]


@pytest.fixture
def tmp_logs(tmp_path, monkeypatch):
    """Keep main's log folder out of the real temp folder."""
    monkeypatch.setattr(rc.tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


def test_main_refuses_with_exit_2(tmp_logs, capsys):
    run = _Runner()
    code = rc.main([], gather=lambda p: {**_gather_ok(p), "env": {"MSYSTEM": "MINGW64"}}, run=run)
    assert code == 2 and "PowerShell" in capsys.readouterr().out
    assert run.parts == [] and list(tmp_logs.iterdir()) == []


def test_main_refuses_without_npm(tmp_logs, capsys):
    run = _Runner()
    assert rc.main([], gather=lambda p: {**_gather_ok(p), "npm": None}, run=run) == 2
    out = capsys.readouterr().out
    assert "Node.js" in out and "npm ci --prefix frontend" in out and run.parts == []


def test_main_runs_all_parts_in_order(tmp_logs, capsys):
    run = _Runner()
    assert rc.main([], gather=_gather_ok, run=run) == 0
    assert run.names == PART_NAMES
    assert [log.name for log in run.logs] == ["interface-build.log", "frontend-tests.log", "backend-tests.log",
                                              "browser-tests.log", "onedrive-test.log"]
    out = capsys.readouterr().out
    assert out.count("MyLaTeX release check 0.1.4") == 2  # before the parts and in the report
    assert "Commit abc1234  tree " + "a" * 12 + "  public tree " + "a" * 12 in out
    assert "PASS  same tree as public" in out and "Result: PASS" in out
    assert run.logs[0].parent.parent == tmp_logs and run.logs[0].parent.is_dir()


def test_main_prints_the_tree_result_before_the_first_part(tmp_logs, capsys):
    run = _Runner()
    seen = []
    run.on_call = lambda: seen.append(capsys.readouterr().out) if not seen else None
    rc.main([], gather=lambda p: {**_gather_ok(p), "public_tree": "b" * 40}, run=run)
    assert "FAIL  same tree as public" in seen[0] and "b" * 12 in seen[0]
    assert "FAIL  same tree as public" in capsys.readouterr().out  # and again in the final report


def test_main_unreadable_public_tree_still_runs_parts(tmp_logs, capsys):
    run = _Runner()
    code = rc.main([], gather=lambda p: {**_gather_ok(p), "public_tree": None}, run=run)
    out = capsys.readouterr().out
    assert code == 1 and run.names == PART_NAMES and "public tree unreadable" in out
    assert "FAIL  same tree as public" in out


def test_main_failed_interface_build_skips_browser(tmp_logs, capsys):
    run = _Runner({"interface build": "FAIL"})
    assert rc.main([], gather=_gather_ok, run=run) == 1
    assert "browser tests" not in run.names and len(run.names) == 4
    out = capsys.readouterr().out
    assert "SKIP  browser tests" in out and "the interface build failed" in out


def test_main_skip_is_not_failure(tmp_logs):
    assert rc.main([], gather=_gather_ok, run=_Runner({"OneDrive test": "SKIP"})) == 0


def test_main_interrupted_prints_report_and_returns_130(tmp_logs, capsys):
    run = _Runner(interrupt_on="backend tests")
    assert rc.main([], gather=_gather_ok, run=run) == 130
    assert run.names == ["interface build", "frontend tests", "backend tests"]
    out = capsys.readouterr().out
    assert "FAIL  backend tests" in out and "interrupted" in out and "Result: FAIL" in out


def test_main_passes_miktex_install_on(tmp_logs, capsys):
    run = _Runner()
    assert rc.main(["--run-miktex-install"], gather=_gather_ok, run=run) == 0
    flagged = {p.name for p in run.parts if "--run-miktex-install" in p.command}
    assert flagged == {"backend tests", "browser tests"}
    assert "Package-install tests: included" in capsys.readouterr().out


def test_main_reads_typing_loss_from_browser_output(tmp_logs, capsys):
    run = _Runner(output="Typing lost when killed: browser 4.8 s\n")
    rc.main([], gather=_gather_ok, run=run)
    assert "Typing lost when killed: browser 4.8 s" in capsys.readouterr().out


def test_main_gathers_from_the_public_argument(tmp_logs):
    seen = []
    rc.main(["--public", "elsewhere"], gather=lambda p: seen.append(p) or _gather_ok(p), run=_Runner())
    assert seen == [Path("elsewhere")]
    assert rc.parse_args([]).public == rc.DEFAULT_PUBLIC
