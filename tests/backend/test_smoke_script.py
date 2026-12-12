"""scripts/ci/smoke.py: the smoke script the cloud checks run against an installed MyLaTeX. The unit tests cover the
project maker and the snapshot; the end-to-end tests run the script as a subprocess against the dev venv's editable
`mylatex`, with LOCALAPPDATA and PROGRAMDATA pointed at temp folders (conftest)."""
import importlib.metadata
import asyncio
import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "smoke.py"
VERSION = importlib.metadata.version("mylatex")


def load_smoke():
    spec = importlib.util.spec_from_file_location("smoke_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- unit tests

def test_make_projects_covers_every_engine_and_tool(tmp_path):
    smoke = load_smoke()
    folders = smoke.make_projects(tmp_path)
    assert sorted(f.name for f in folders) == sorted(
        f"{e} {t}" for e in ("pdflatex", "xelatex", "lualatex") for t in ("bibtex", "biber"))
    for folder in folders:
        engine, tool = folder.name.split(" ")
        tex = (folder / "main.tex").read_text(encoding="utf-8")
        assert tex.startswith(f"% !TEX program = {engine}\n")
        assert "Hello from the smoke test." in tex
        if tool == "bibtex":
            assert "\\bibliographystyle{plain}" in tex and "\\bibliography{refs}" in tex
            assert "biblatex" not in tex
        else:
            assert "backend=biber" in tex and "\\addbibresource{refs.bib}" in tex and "\\printbibliography" in tex
            assert "\\bibliographystyle" not in tex
        bib = (folder / "refs.bib").read_text(encoding="utf-8")
        key = bib.split("{", 1)[1].split(",", 1)[0]
        assert f"\\cite{{{key}}}" in tex


def test_make_projects_no_perl_makes_one(tmp_path):
    smoke = load_smoke()
    folders = smoke.make_projects(tmp_path, no_perl=True)
    assert [f.name for f in folders] == ["pdflatex bibtex"]


def test_snapshot_detects_change_add_and_remove(tmp_path):
    smoke = load_smoke()
    (tmp_path / "a.tex").write_text("a", encoding="utf-8")
    (tmp_path / "b.tex").write_text("b", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.tex").write_text("c", encoding="utf-8")
    before = smoke.snapshot(tmp_path)
    assert sorted(before) == ["a.tex", "b.tex", "sub/c.tex"]
    assert smoke.snapshot(tmp_path) == before
    (tmp_path / "a.tex").write_text("changed", encoding="utf-8")
    changed = smoke.snapshot(tmp_path)
    assert {k for k in changed if changed[k] != before.get(k)} == {"a.tex"}
    (tmp_path / "new.tex").write_text("n", encoding="utf-8")
    assert set(smoke.snapshot(tmp_path)) - set(before) == {"new.tex"}
    (tmp_path / "b.tex").unlink()
    assert set(before) - set(smoke.snapshot(tmp_path)) == {"b.tex"}


def test_expect_build_root_parsing():
    smoke = load_smoke()
    base = ["--work", "w", "--expect-version", "1.0.0"]
    assert smoke.parse_args(base).expect_build_root is None
    assert smoke.parse_args([*base, "--expect-build-root", "programdata"]).expect_build_root == "programdata"
    assert smoke.parse_args([*base, "--expect-build-root", "appdata"]).expect_build_root == "appdata"
    with pytest.raises(SystemExit):
        smoke.parse_args([*base, "--expect-build-root", "elsewhere"])


def test_build_roots_choose_one_or_both(monkeypatch, tmp_path):
    smoke = load_smoke()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    appdata = tmp_path / "local" / "LocalLaTeXStudio" / "builds"
    programdata = tmp_path / "pd" / "LocalLaTeXStudio" / "builds"
    assert smoke.build_roots() == [appdata, programdata]
    assert smoke.build_roots("appdata") == [appdata]
    assert smoke.build_roots("programdata") == [programdata]


def test_pdfs_since_looks_only_under_the_chosen_root(monkeypatch, tmp_path):
    smoke = load_smoke()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    in_app, in_pd = (r / "abc" / "main.pdf" for r in smoke.build_roots())
    for pdf in (in_app, in_pd):
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(b"%PDF")
    assert smoke.pdfs_since(0) == {in_app, in_pd}
    assert smoke.pdfs_since(0, "appdata") == {in_app}
    assert smoke.pdfs_since(0, "programdata") == {in_pd}


def test_smoke_does_not_import_studio():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "import studio" not in source and "from studio" not in source


# ---------------------------------------------------------------- end to end

def smoke_env(path_dirs=None) -> dict:
    """The dev venv's Scripts folder first on PATH, so `mylatex` is the editable install of this worktree."""
    venv_scripts = str(Path(sys.executable).parent)
    rest = path_dirs if path_dirs is not None else os.environ["PATH"].split(os.pathsep)
    return dict(os.environ, PATH=os.pathsep.join([venv_scripts, *rest]))


def run_smoke(tmp_path, *extra, env=None):
    work = tmp_path / "Thèse 1"
    return subprocess.run([sys.executable, str(SCRIPT), "--work", str(work), *extra],
                          env=env or smoke_env(), capture_output=True, text=True, encoding="utf-8", timeout=900)


def _alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True)
    return f'"{pid}"' in out.stdout


def _kill_backend() -> None:
    """Whatever the script left running in the temp app data, so a failing test leaves nothing behind."""
    path = Path(os.environ["LOCALAPPDATA"]) / "LocalLaTeXStudio" / "instance.json"
    if path.exists():
        pid = json.loads(path.read_text(encoding="utf-8"))["pid"]
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


@pytest.fixture
def backend_cleanup():
    yield
    _kill_backend()


def assert_backend_gone(stdout: str) -> None:
    """The script names the backend's pid on its stop line; that pid must have exited. Failing to find the line (and
    so the pid) fails the test, so this cannot pass without a pid to check."""
    match = re.search(r"^ok  stop backend \(pid (\d+) exited\)$", stdout, re.MULTILINE)
    assert match, "no 'ok  stop backend (pid N exited)' line:\n" + stdout
    pid = int(match.group(1))
    assert not _alive(pid), f"the backend (pid {pid}) is still running"


@pytest.mark.tex
def test_smoke_passes_against_the_dev_install(tmp_path, backend_cleanup):
    result = run_smoke(tmp_path, "--expect-version", VERSION)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines and all(line.startswith("ok") for line in lines), result.stdout
    assert_backend_gone(result.stdout)


@pytest.mark.tex
def test_smoke_stops_the_backend_after_a_failure(tmp_path, backend_cleanup):
    result = run_smoke(tmp_path, "--expect-version", "0.0.0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert any(line.startswith("FAIL") and "version" in line for line in result.stdout.splitlines()), result.stdout
    assert "ok  start backend" in result.stdout, result.stdout
    assert_backend_gone(result.stdout)


@pytest.mark.tex
def test_smoke_no_perl_reports_perl(tmp_path, backend_cleanup):
    dirs = [d for d in os.environ["PATH"].split(os.pathsep) if d and not (Path(d) / "perl.exe").is_file()]
    assert any((Path(d) / "latexmk.exe").is_file() for d in dirs), "the MiKTeX folder was dropped"
    result = run_smoke(tmp_path, "--expect-version", VERSION, "--expect-no-perl", env=smoke_env(dirs))
    assert result.returncode == 0, result.stdout + result.stderr


def test_alive_counts_a_tasklist_timeout_as_alive(monkeypatch):
    smoke = load_smoke()

    def hang(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(smoke.subprocess, "run", hang)
    assert smoke._alive(4242) is True


def test_stop_backend_kills_when_the_backend_does_not_quit(monkeypatch):
    smoke = load_smoke()
    calls = []
    monkeypatch.setattr(smoke, "_alive", lambda pid: True)
    monkeypatch.setattr(smoke, "QUIT_WAIT_S", 0)
    monkeypatch.setattr(smoke.time, "sleep", lambda s: None)
    monkeypatch.setattr(smoke.subprocess, "run", lambda *a, **k: calls.append((a, k)))
    note = smoke.stop_backend(None, None, 4242)
    assert "pid 4242" in note and "killed" in note
    assert calls and calls[0][0][0][:3] == ["taskkill", "/PID", "4242"] and calls[0][1]["timeout"] > 0


def test_stop_backend_reports_nothing_when_the_pid_has_exited(monkeypatch):
    smoke = load_smoke()
    monkeypatch.setattr(smoke, "_alive", lambda pid: False)
    assert smoke.stop_backend(None, None, 4242) is None


def _run_checks_with_a_failing_start_check(smoke, tmp_path, monkeypatch, instance):
    """run_checks with no real bridge: the start check fails, and read_instance gives `instance`. Returns the
    pids stop_backend was given and the Report's output lines."""
    stopped, lines = [], []

    @contextlib.asynccontextmanager
    async def fake_session(*args, **kwargs):
        yield object()

    async def failing_check(*args):
        return "project_info in an unregistered folder gave no error"

    monkeypatch.setattr(smoke.shutil, "which", lambda name: "mylatex")
    monkeypatch.setattr(smoke, "check_version", lambda *a: None)
    monkeypatch.setattr(smoke, "make_projects", lambda *a, **k: [])
    monkeypatch.setattr(smoke, "mcp_session", fake_session)
    monkeypatch.setattr(smoke, "check_start_backend", failing_check)
    monkeypatch.setattr(smoke, "read_instance", lambda: instance)
    monkeypatch.setattr(smoke, "stop_backend", lambda client, base, pid: stopped.append(pid))
    monkeypatch.setattr("builtins.print", lambda *a, **k: lines.append(" ".join(map(str, a))))
    args = smoke.parse_args(["--work", str(tmp_path / "w"), "--expect-version", "1.0.0"])
    asyncio.run(smoke.run_checks(args, smoke.Report()))
    return stopped, lines


def test_a_backend_whose_start_check_failed_is_still_stopped(tmp_path, monkeypatch):
    smoke = load_smoke()
    stopped, lines = _run_checks_with_a_failing_start_check(smoke, tmp_path, monkeypatch, {"pid": 4242, "port": 1})
    assert stopped == [4242]
    assert any(line.startswith("FAIL start backend") for line in lines), lines
    assert "ok  stop backend (pid 4242 exited)" in lines, lines


def test_no_backend_and_no_instance_says_so_once(tmp_path, monkeypatch):
    smoke = load_smoke()
    stopped, lines = _run_checks_with_a_failing_start_check(smoke, tmp_path, monkeypatch, None)
    assert stopped == []
    assert [line for line in lines if line.startswith("FAIL stop backend: no backend pid")], lines


def test_tail_of_keeps_the_last_lines_and_survives_a_missing_file(tmp_path):
    smoke = load_smoke()
    log = tmp_path / "err.txt"
    log.write_text("\n".join(f"line {i}" for i in range(50)) + "\n\n", encoding="utf-8")
    assert smoke.tail_of(log, 3) == "line 47 | line 48 | line 49"
    assert smoke.tail_of(tmp_path / "missing.txt") == ""


def test_annotation_is_one_line_escaped_and_truncated():
    smoke = load_smoke()
    line = smoke.annotation("project a b", "100% bad\r\nsecond\nline " + "x" * 2000)
    assert line.startswith("::error title=smoke::project a b: 100%25 bad second line xxx")
    assert "\n" not in line and "\r" not in line
    assert len(line) < len("::error title=smoke::project a b: ") + 900 + 5


def test_fail_prints_an_annotation_only_on_github_actions(monkeypatch, capsys):
    smoke = load_smoke()
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    smoke.Report().fail("c", "d")
    assert "::error" not in capsys.readouterr().out
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    smoke.Report().fail("c", "d")
    out = capsys.readouterr().out
    assert out.splitlines() == ["FAIL c: d", "::error title=smoke::c: d"]
