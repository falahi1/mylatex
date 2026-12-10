import os
import sys

import pytest

from studio.tex.invoke import InstallerNotDisabled, clean_env, kpsewhich_argv, run_tool


def test_clean_env_strips_msys_and_search_paths(monkeypatch):
    for k in ("MSYSTEM", "TEXINPUTS", "BIBINPUTS"):
        monkeypatch.setenv(k, "x")
    env = clean_env()
    assert not {"MSYSTEM", "TEXINPUTS", "BIBINPUTS"} & set(env)


def test_clean_env_prepends_bin_dir_and_applies_extra():
    env = clean_env("C:\\tex\\bin", {"TEXINPUTS": "C:\\p;"})
    assert env["PATH"].startswith("C:\\tex\\bin;") and env["TEXINPUTS"] == "C:\\p;"


@pytest.mark.parametrize("runtime", ["msys-2.0.dll", "cygwin1.dll"])
def test_clean_env_drops_path_folders_of_an_msys_or_cygwin_perl(runtime, tmp_path, monkeypatch):
    posix, native, system = tmp_path / "usr_bin", tmp_path / "native", tmp_path / "system32"
    for d in (posix, native, system):
        d.mkdir()
    (posix / runtime).write_bytes(b"")
    (posix / "perl.exe").write_bytes(b"")
    (native / "perl.exe").write_bytes(b"")
    (system / runtime).write_bytes(b"")  # an installer's stray copy of the runtime, with no Perl beside it
    monkeypatch.setenv("PATH", f"{posix};{native};{system}")
    env = clean_env("C:\\tex\\bin")
    assert env["PATH"].split(";") == ["C:\\tex\\bin", str(native), str(system)]


def test_kpsewhich_disables_installer_by_default():
    assert kpsewhich_argv("a.sty") == ["kpsewhich", "--miktex-disable-installer", "a.sty"]
    assert kpsewhich_argv("a.sty", enable_installer=True) == ["kpsewhich", "--miktex-enable-installer", "a.sty"]


@pytest.mark.parametrize("argv", [
    ["kpsewhich", "zz.sty"], ["C:/tex/bin/pdflatex.exe", "x.tex"], ["XeLaTeX.EXE", "x.tex"], ["lualatex", "x.tex"],
    ["bibtex", "main"], ["biber", "main.bcf"], ["makeindex", "x.idx"], ["xdvipdfmx", "x.xdv"],
    ["miktex", "packages", "list"], ["synctex", "view"], ["latexmk", "x.tex"],
    ["kpsewhich", "--miktex-enable-installer", "zz.sty"],
    # a trailing dot or space names the same program on Windows
    ["pdflatex.", "x.tex"], ["C:/tex/XeLaTeX.exe.", "x.tex"], ["lualatex. ", "x.tex"], ["kpsewhich.", "zz.sty"],
    # MiKTeX's font tools and any other miktex-* program
    ["miktex-maketfm", "zzfakefontqq"], ["miktex-makepk", "zzfakefontqq"], ["miktex-makemf", "zzfakefontqq"],
    ["miktex-mf", "x"], ["miktex-hbf2gf", "x"], ["miktex-ttf2pk", "x"], ["miktex-futuretool.exe", "x"],
    ["initexmf", "--show-config-value=[MPM]AutoInstall"],
    # both an enable and a disable flag: the later one may win
    ["kpsewhich", "--miktex-disable-installer", "--miktex-enable-installer", "zz.sty"],
    ["kpsewhich", "--miktex-enable-installer", "--miktex-disable-installer", "zz.sty"],
    ["pdflatex", "--disable-installer", "--enable-installer", "x.tex"],
])
def test_run_tool_refuses_a_tex_tool_without_its_installer_off_flag(argv, monkeypatch):
    def no_start(*a, **k):
        raise AssertionError("no process may start")
    monkeypatch.setattr("studio.tex.invoke.subprocess.Popen", no_start)
    with pytest.raises(InstallerNotDisabled):
        run_tool(argv, 5, {})


@pytest.mark.parametrize("argv", [
    ["no-such-dir\\kpsewhich", "--miktex-disable-installer", "zz.sty"],
    ["no-such-dir\\pdflatex.exe", "--disable-installer", "x.tex"],
    ["no-such-dir\\makeindex", "--miktex-disable-installer", "x.idx"],
    ["no-such-dir\\miktex", "--disable-installer", "packages", "list"],
    ["no-such-dir\\biber", "--version"],
    ["no-such-dir\\pdflatex.", "--disable-installer", "x.tex"],
    ["no-such-dir\\miktex-maketfm", "--disable-installer", "zzfakefontqq"],
    ["no-such-dir\\miktex-hbf2gf.exe", "--miktex-disable-installer", "zzfakefontqq"],
    ["no-such-dir\\initexmf", "--disable-installer", "--show-config-value=[MPM]AutoInstall"],
])
def test_run_tool_starts_a_tex_tool_with_the_flag_or_a_lone_version(argv):
    with pytest.raises(FileNotFoundError):  # the start was attempted: the check let it through
        run_tool(argv, 5, {})


def test_only_an_explicit_caller_may_start_a_tool_with_the_installer_on(monkeypatch):
    def not_started(argv, *a, **k):  # stands in for the start, which the test guard would refuse
        raise FileNotFoundError(argv[0])
    monkeypatch.setattr("studio.tex.invoke.subprocess.Popen", not_started)
    with pytest.raises(FileNotFoundError):
        run_tool(["no-such-dir\\kpsewhich", "--miktex-enable-installer", "zz.sty"], 5, {}, allow_installer=True)
    with pytest.raises(FileNotFoundError):
        run_tool(["no-such-dir\\miktex", "packages", "update-package-database"], 5, {}, allow_installer=True)


def test_run_tool_captures_output_and_times_out():
    r = run_tool([sys.executable, "-c", "print('hi')"], 20, dict(os.environ))
    assert (r.returncode, r.output.strip(), r.timed_out) == (0, "hi", False)
    r = run_tool([sys.executable, "-c", "import time; time.sleep(30)"], 1, dict(os.environ))
    assert r.timed_out is True


def test_run_tool_returns_on_time_when_an_orphan_holds_the_pipe():
    """The tool exits at once but leaves a grandchild holding stdout, which taskkill /T cannot reach."""
    import subprocess
    import time
    # the parent detaches from the tree by exiting before the timeout is hit
    detached = ("import subprocess, sys; "
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)']); "
                "print(p.pid, flush=True)")
    t0 = time.monotonic()
    r = run_tool([sys.executable, "-c", detached], 1, dict(os.environ))
    elapsed = time.monotonic() - t0
    try:
        assert r.timed_out is True
        assert elapsed < 5, f"run_tool took {elapsed:.1f} s with a 1 s timeout"
    finally:
        pids = [int(w) for w in r.output.split() if w.isdigit()]
        for pid in pids:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    assert pids, "the orphan's pid should be in the partial output"
